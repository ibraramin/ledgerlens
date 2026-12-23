#!/usr/bin/env bash
# Build the static demo snapshot (Plan 5, ADR-0004) from a clean compose stack:
#   upload fixture set -> wait for deterministic processing/OCR -> build snapshot
#   (reconciliations, presets, page images, originals) -> verify -> tear down.
# Leaves no containers/volumes behind. Log: DEMO_LOG (default /var/tmp/opencode/p5-demo-build.log).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

API="${API_BASE:-http://localhost:8000}"
# shellcheck source=scripts/lib/api_curl.sh
source "$ROOT/scripts/lib/api_curl.sh"
LOG="${DEMO_LOG:-/var/tmp/opencode/p5-demo-build.log}"
TMP_DIR="${GATE_TMP_DIR:-/var/tmp/opencode}/p5-demo-build"
OUT="$ROOT/apps/web/public/demo"
FIXTURE_DIR="$ROOT/apps/api/tests/fixtures"
FASTEMBED_DIR="${LL_FASTEMBED_DIR:-$HOME/models/ledgerlens/fastembed}"

mkdir -p "$TMP_DIR" "$(dirname "$LOG")"
: > "$LOG"
exec > >(tee -a "$LOG") 2>&1

echo "== demo snapshot build start $(date -Iseconds)"

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
set -a
# shellcheck disable=SC1091
source deploy/.env
set +a

OVERRIDE="$TMP_DIR/compose.p5demo.yml"
if [ -d "$FASTEMBED_DIR" ] && find "$FASTEMBED_DIR" -name '*.onnx' -print -quit | grep -q .; then
  EMBEDDING_MODE="fastembed"
  cat > "$OVERRIDE" <<YAML
services:
  api:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_CACHE_DIR: /models/fastembed
      LL_EMBEDDINGS_PROVIDER: fastembed
      LL_RERANKER_PROVIDER: fastembed
    volumes:
      - $FASTEMBED_DIR:/models/fastembed:ro
  worker:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_CACHE_DIR: /models/fastembed
      LL_EMBEDDINGS_PROVIDER: fastembed
      LL_RERANKER_PROVIDER: fastembed
    volumes:
      - $FASTEMBED_DIR:/models/fastembed:ro
YAML
else
  EMBEDDING_MODE="hash"
  cat > "$OVERRIDE" <<'YAML'
services:
  api:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
  worker:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
YAML
fi

COMPOSE_BASE=(docker compose -f "$ROOT/deploy/docker-compose.yml")
COMPOSE=(docker compose -f "$ROOT/deploy/docker-compose.yml" -f "$OVERRIDE")
cleanup() {
  "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

"${COMPOSE_BASE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
echo "== starting stack (extraction=never, embeddings=$EMBEDDING_MODE)"
"${COMPOSE[@]}" up -d --build --wait db redis api worker

for _ in $(seq 1 120); do
  if api_curl -fsS "$API/ready" | grep -q '"status":"ready"'; then break; fi
  sleep 1
done
api_curl -fsS "$API/ready" | grep -q '"status":"ready"' || {
  echo "backend not ready: $(api_curl -fsS "$API/ready" || true)" >&2
  exit 1
}
echo "backend ready: $(api_curl -fsS "$API/health")"
LL_LOGIN="$(api_curl -fsS -X POST "$API/api/v1/auth/login" -H 'Content-Type: application/json' \
  -d "$(jq -n --arg e "${LL_ADMIN_EMAIL}" --arg p "${LL_ADMIN_PASSWORD}" '{email:$e,password:$p}')")"
LL_TOKEN="$(echo "$LL_LOGIN" | jq -r '.access_token // empty')"
[ -n "$LL_TOKEN" ] || { echo "admin login failed: $LL_LOGIN" >&2; exit 1; }
export LL_API_TOKEN="$LL_TOKEN"

# --- upload fixture set (10 docs: PDFs, scans/OCR, spreadsheets, corrupt PDF) ---
FIXTURES=(
  sample_invoice.pdf
  multi_page.pdf
  incomplete_slip.pdf
  scanned_invoice.pdf
  scanned_invoice.png
  invoice_two_sheet.xlsx
  invoice_kv_table.csv
  invoice_table.xls
  flat_invoices.csv
  hostile/truncated.pdf
)
UPLOAD_ARGS=()
for rel in "${FIXTURES[@]}"; do
  [ -f "$FIXTURE_DIR/$rel" ] || {
    echo "missing fixture: $FIXTURE_DIR/$rel (run: uv run python scripts/gen_fixtures.py)" >&2
    exit 1
  }
  UPLOAD_ARGS+=(-F "files=@$FIXTURE_DIR/$rel")
done
UPLOAD="$(api_curl -fsS -X POST "$API/api/v1/documents" "${UPLOAD_ARGS[@]}" -F "batch_name=p5-demo-snapshot")"
UPLOADED="$(echo "$UPLOAD" | jq -r '.documents | length')"
DUPLICATES="$(echo "$UPLOAD" | jq -r '.duplicates | length')"
echo "== uploaded documents=$UPLOADED duplicates=$DUPLICATES"
[ "$UPLOADED" -eq "${#FIXTURES[@]}" ] || {
  echo "upload count mismatch (expected ${#FIXTURES[@]}): $UPLOAD" >&2
  exit 1
}

# --- wait until every document is terminal (OCR may take a while) ---
echo "== waiting for processing"
DEADLINE=$(( $(date +%s) + 360 ))
while :; do
  LIST="$(api_curl -fsS "$API/api/v1/documents?limit=100")"
  PENDING="$(echo "$LIST" | jq '[.items[] | select(.status == "queued" or .status == "processing")] | length')"
  if [ "$PENDING" -eq 0 ]; then break; fi
  if [ "$(date +%s)" -ge "$DEADLINE" ]; then
    echo "timeout waiting for documents ($PENDING pending)" >&2
    echo "$LIST" | jq -c '.items[] | {filename, status, stage, progress}' >&2
    exit 1
  fi
  sleep 1
done
echo "$LIST" | jq -r '.items | group_by(.status)[] | "status \(.[0].status): \(length)"'
echo "$LIST" | jq -r '.items[] | select(.status == "failed") | "failed: \(.filename) [\(.error_code)] \(.error_message)"'
echo "$LIST" | jq -r '.items[] | "doc \(.filename): status=\(.status) doc_type=\(.doc_type) supplier=\(.supplier_name) needs_review=\(.needs_review)"'

# --- build snapshot (auto reconcile + manual demo pair + presets + assets) ---
python3 "$ROOT/scripts/build_demo_snapshot.py" --api "$API" --out "$OUT"

# --- verify snapshot + assets ---
python3 - "$OUT/snapshot.json" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
data = json.loads(path.read_text(encoding="utf-8"))
assert data["version"] == 1, "snapshot version"
assert len(data["documents"]) >= 8, "need >= 8 documents"
assert any(doc.get("needs_review") for doc in data["documents"]), "need a needs_review doc"
assert any(doc.get("status") == "failed" for doc in data["documents"]), "need a failed doc"
assert len(data["reconciliations"]) >= 1, "need a reconciliation"
presets = data["search_presets"]
assert any(items for items in presets["semantic"].values()), "semantic presets empty"
assert any(items for items in presets["hybrid"].values()), "hybrid presets empty"
assert data["search_chunks"], "no search chunks"
missing = []
for rel in data.get("files", {}).values():
    if not (path.parent / rel).is_file():
        missing.append(rel)
for pages in data.get("page_images", {}).values():
    for rel in pages.values():
        if not (path.parent / rel).is_file():
            missing.append(rel)
assert not missing, f"missing assets: {missing[:5]}"
print(
    "verified snapshot: docs=%d reconciliations=%d presets=%d/%d chunks=%d assets=%d"
    % (
        len(data["documents"]),
        len(data["reconciliations"]),
        len(presets["semantic"]),
        len(presets["hybrid"]),
        len(data["search_chunks"]),
        len(data.get("files", {})) + sum(len(v) for v in data.get("page_images", {}).values()),
    )
)
PY

SIZE_KB="$(du -sk "$OUT" | awk '{print $1}')"
SIZE_MB="$(awk -v kb="$SIZE_KB" 'BEGIN { printf "%.2f", kb / 1024 }')"
echo "== demo artifacts: ${SIZE_MB} MB at $OUT ($(find "$OUT" -type f | wc -l | tr -d ' ') files)"
if [ "$SIZE_KB" -gt 8192 ]; then
  echo "WARNING: demo artifacts exceed 8 MB (${SIZE_MB} MB) — lower --dpi or drop non-essential files"
fi

cleanup
trap - EXIT
echo "DEMO-SNAPSHOT OK (log=$LOG, embeddings=$EMBEDDING_MODE)"
