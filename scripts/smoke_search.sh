#!/usr/bin/env bash
# End-to-end Plan-4 smoke against a clean compose stack:
#   upload 3 docs (PDF + 2 CSVs) -> indexing/chunks -> hybrid search + snippets ->
#   rerank -> mini MRR/latency eval -> reconciliation (field mismatch + CROSS_DOC_MISMATCH) ->
#   CSV export non-empty -> stats -> failed-job reprocess works (simulated transient failure).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

API="${API_BASE:-http://localhost:8000}"
# shellcheck source=scripts/lib/api_curl.sh
source "$ROOT/scripts/lib/api_curl.sh"
TMP_DIR="${GATE_TMP_DIR:-/var/tmp/opencode}/p4-smoke-search"
QUALITY_LOG="${QUALITY_LOG:-/var/tmp/opencode/p4-search-quality.log}"
FASTEMBED_DIR="${LL_FASTEMBED_DIR:-$HOME/models/ledgerlens/fastembed}"
mkdir -p "$TMP_DIR" "$(dirname "$QUALITY_LOG")"

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
set -a
# shellcheck disable=SC1091
source deploy/.env
set +a
DB_USER="${POSTGRES_USER:-ledgerlens}"
DB_NAME="${POSTGRES_DB:-ledgerlens}"

OVERRIDE="$TMP_DIR/compose.p4.yml"
if [ -d "$FASTEMBED_DIR" ] && find "$FASTEMBED_DIR" -name '*.onnx' -print -quit | grep -q .; then
  cat > "$OVERRIDE" <<YAML
services:
  api:
    environment:
      LL_EMBEDDINGS_CACHE_DIR: /models/fastembed
      LL_EMBEDDINGS_PROVIDER: fastembed
      LL_RERANKER_PROVIDER: fastembed
    volumes:
      - $FASTEMBED_DIR:/models/fastembed:ro
  worker:
    environment:
      LL_EMBEDDINGS_CACHE_DIR: /models/fastembed
      LL_EMBEDDINGS_PROVIDER: fastembed
      LL_RERANKER_PROVIDER: fastembed
    volumes:
      - $FASTEMBED_DIR:/models/fastembed:ro
YAML
  EMBEDDING_MODE="fastembed"
else
  cat > "$OVERRIDE" <<'YAML'
services:
  api:
    environment:
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
  worker:
    environment:
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
YAML
  EMBEDDING_MODE="hash-fallback"
fi
COMPOSE=(docker compose -f deploy/docker-compose.yml -f "$OVERRIDE")

cleanup() { "${COMPOSE[@]}" down >/dev/null 2>&1 || true; }
trap cleanup EXIT

"${COMPOSE[@]}" down -v >/dev/null 2>&1 || true
"${COMPOSE[@]}" up -d --build --wait db redis api worker

wait_terminal() { # $1 document id -> stdout terminal status JSON
  local id="$1" body st
  for _ in $(seq 1 480); do
    body="$(api_curl -fsS "$API/api/v1/documents/$id/status")"
    st="$(echo "$body" | jq -r '.status')"
    if [ "$st" = "completed" ] || [ "$st" = "failed" ]; then
      echo "$body"
      return 0
    fi
    sleep 0.25
  done
  echo "timeout waiting for document $id" >&2
  return 1
}

# --- synthetic documents -----------------------------------------------------
(cd apps/api && uv run python - "$TMP_DIR" <<'PY'
import sys
from pathlib import Path
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

out = Path(sys.argv[1])
pdf = canvas.Canvas(str(out / "acme-invoice.pdf"), pagesize=letter)
lines = [
    "INVOICE",
    "Invoice No: INV-SMOKE-1001",
    "Invoice Date: 2026-04-01",
    "Bill From: ACME SUPPLIES LTD",
    "Bill To: Globex Corporation",
    "Currency: USD",
    "Widget components supply for office equipment",
    "Subtotal 1000.00",
    "Tax 100.00",
    "Total 1100.00",
]
y = 740
for line in lines:
    pdf.drawString(50, y, line)
    y -= 20
pdf.save()
header = (
    "Invoice Number,Invoice Date,Supplier Name,Customer Name,Currency,"
    "Subtotal,Tax,Total\n"
)
(out / "beta-invoice.csv").write_text(
    header
    + "INV-SMOKE-1002,2026-04-02,Beta Office Furnishings,Globex Corporation,USD,200.00,20.00,220.00\n",
    encoding="utf-8",
)
(out / "acme-sheet.csv").write_text(
    header
    + "INV-SMOKE-1001,2026-04-01,ACME SUPPLIES LTD,Globex Corporation,USD,1000.00,100.00,1090.00\n",
    encoding="utf-8",
)
PY
)

echo "== upload 3 docs (embeddings=$EMBEDDING_MODE)"
UPLOAD="$(api_curl -fsS -X POST "$API/api/v1/documents" \
  -F "files=@$TMP_DIR/acme-invoice.pdf;filename=acme-invoice.pdf;type=application/pdf" \
  -F "files=@$TMP_DIR/beta-invoice.csv;filename=beta-invoice.csv;type=text/csv" \
  -F "files=@$TMP_DIR/acme-sheet.csv;filename=acme-sheet.csv;type=text/csv" \
  -F "batch_name=p4-smoke")"
echo "$UPLOAD" | jq -e '.documents | length == 3' >/dev/null || {
  echo "upload failed: $UPLOAD" >&2; exit 1;
}
ACME_ID="$(echo "$UPLOAD" | jq -r '.documents[] | select(.filename == "acme-invoice.pdf") | .id')"
BETA_ID="$(echo "$UPLOAD" | jq -r '.documents[] | select(.filename == "beta-invoice.csv") | .id')"
SHEET_ID="$(echo "$UPLOAD" | jq -r '.documents[] | select(.filename == "acme-sheet.csv") | .id')"
for id in "$ACME_ID" "$BETA_ID" "$SHEET_ID"; do
  TERM="$(wait_terminal "$id")"
  echo "$TERM" | jq -e '.status == "completed"' >/dev/null || {
    echo "document $id failed: $TERM" >&2; exit 1;
  }
done
echo "$UPLOAD" | jq -e '[.documents[].batch_id] | unique | length == 1 and .[0] != null' >/dev/null

echo "== chunks + embeddings"
EMBED_MODEL="$("${COMPOSE[@]}" exec -T db psql -U "$DB_USER" -d "$DB_NAME" -tAc \
  "SELECT coalesce(min(embedding_model),'NONE') FROM document_chunks WHERE document_id='$ACME_ID'")"
echo "embedding_model=$EMBED_MODEL"
[ "$EMBED_MODEL" != "NONE" ] || { echo "no embeddings stored" >&2; exit 1; }

echo "== SSE connected event"
SSE_HEAD="$(timeout 3 api_curl -sN "$API/api/v1/events/stream" || true)"
echo "$SSE_HEAD" | grep -q '^event: connected$' || {
  echo "SSE stream did not emit connected event: $SSE_HEAD" >&2; exit 1;
}

echo "== hybrid search + rerank + snippets"
HYBRID="$(api_curl -fsS --get "$API/api/v1/search" \
  --data-urlencode "q=widget components supply" \
  --data-urlencode "mode=hybrid" \
  --data-urlencode "rerank=true" \
  --data-urlencode "limit=10")"
echo "$HYBRID" | jq -e '
  (.items | length) > 0
  and .items[0].document.filename == "acme-invoice.pdf"
  and (.items[0].snippet | length) > 0
  and .items[0].page_no == 1
  and .items[0].score_breakdown.rrf != null
' >/dev/null || { echo "hybrid search assertions failed: $HYBRID" >&2; exit 1; }
echo "$HYBRID" | jq -c '{mode, total, reranked, took_ms, top: .items[0].document.filename, snippet: .items[0].snippet}'

echo "== mini MRR / latency eval (keyword vs hybrid)"
python3 "$ROOT/scripts/search_eval_mini.py" --api "$API" \
  --queries "$ROOT/eval/search_mini.json" --log "$QUALITY_LOG" | tee "$TMP_DIR/quality.json"

echo "== reconciliation (seeded total perturbation)"
REPORT="$(api_curl -fsS -X POST "$API/api/v1/reconciliations" \
  -H 'Content-Type: application/json' \
  -d "{\"source_document_id\":\"$SHEET_ID\",\"target_document_id\":\"$ACME_ID\"}")"
echo "$REPORT" | jq -e '
  .status != "matched"
  and any(.field_results[]; .field == "total" and .status == "mismatch")
  and (.line_item_results | type == "object")
' >/dev/null || { echo "reconciliation assertions failed: $REPORT" >&2; exit 1; }
SHEET_DETAIL="$(api_curl -fsS "$API/api/v1/documents/$SHEET_ID")"
echo "$SHEET_DETAIL" | jq -e '
  any(.findings[]; .rule_code == "CROSS_DOC_MISMATCH" and .status == "open")
' >/dev/null || { echo "missing CROSS_DOC_MISMATCH finding: $SHEET_DETAIL" >&2; exit 1; }
REPORT_COUNT="$(api_curl -fsS "$API/api/v1/reconciliations?document_id=$SHEET_ID" | jq -r '.total')"
[ "$REPORT_COUNT" -ge 1 ] || { echo "reconciliation list empty" >&2; exit 1; }

echo "== export CSV (filtered) + stats"
EXPORT="$(api_curl -fsS -X POST "$API/api/v1/export" -H 'Content-Type: application/json' \
  -d '{"format":"csv"}')"
[ -n "$EXPORT" ] || { echo "empty export" >&2; exit 1; }
printf '%s\n' "$EXPORT" | head -n1 | grep -q '^document_id,filename,status' || {
  echo "unexpected CSV header" >&2; exit 1;
}
printf '%s\n' "$EXPORT" | grep -q 'INV-SMOKE-1001' || {
  echo "CSV missing invoice row" >&2; exit 1;
}
EXPORT_LINES="$(printf '%s\n' "$EXPORT" | wc -l | tr -d ' ')"
[ "$EXPORT_LINES" -ge 4 ] || { echo "export rows too few: $EXPORT_LINES" >&2; exit 1; }

STATS="$(api_curl -fsS "$API/api/v1/stats/overview")"
echo "$STATS" | jq -e '
  .total_documents >= 3 and .total_pages >= 3 and .processing_p95_ms != null
' >/dev/null || { echo "stats assertions failed: $STATS" >&2; exit 1; }
api_curl -fsS "$API/api/v1/stats/timeseries?days=7" | jq -e '.points | length == 7' >/dev/null

echo "== failed job reprocess (simulate transient failure, retry, completes)"
BETA_JOB_ID="$("${COMPOSE[@]}" exec -T db psql -U "$DB_USER" -d "$DB_NAME" -tAc \
  "SELECT id FROM jobs WHERE document_id='$BETA_ID' ORDER BY queued_at DESC LIMIT 1")"
"${COMPOSE[@]}" exec -T db psql -U "$DB_USER" -d "$DB_NAME" -q <<SQL
UPDATE jobs SET status='failed', error_code='TRANSIENT', error_message='simulated failure'
WHERE id='$BETA_JOB_ID';
UPDATE documents SET status='failed', stage='failed', error_code='TRANSIENT',
  error_message='simulated failure' WHERE id='$BETA_ID';
SQL
FAILED_JOBS="$(api_curl -fsS "$API/api/v1/jobs?status=failed&document_id=$BETA_ID")"
echo "$FAILED_JOBS" | jq -e '.total >= 1 and .items[0].id == "'"$BETA_JOB_ID"'"' >/dev/null || {
  echo "failed job not listed: $FAILED_JOBS" >&2; exit 1;
}
RETRY="$(api_curl -fsS -X POST "$API/api/v1/jobs/$BETA_JOB_ID/reprocess")"
echo "$RETRY" | jq -e '.source_job_id == "'"$BETA_JOB_ID"'" and .status == "queued"' >/dev/null
RETRY_JOB_ID="$(echo "$RETRY" | jq -r '.job_id')"
TERM="$(wait_terminal "$BETA_ID")"
echo "$TERM" | jq -e '.status == "completed"' >/dev/null || {
  echo "reprocessed document did not complete: $TERM" >&2; exit 1;
}
NEW_JOB="$(api_curl -fsS "$API/api/v1/jobs/$RETRY_JOB_ID")"
echo "$NEW_JOB" | jq -e '.type == "reprocess" and .status == "succeeded"' >/dev/null || {
  echo "retry job did not succeed: $NEW_JOB" >&2; exit 1;
}

echo "SMOKE-SEARCH OK (embedding_model=$EMBED_MODEL, export_lines=$EXPORT_LINES, quality_log=$QUALITY_LOG)"
