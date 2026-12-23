#!/usr/bin/env bash
# End-to-end smoke test for the Plan 1 walking skeleton against a running stack.
# Idempotent: re-running against an already-populated database reuses the duplicate.
# Set EXPECT_FRESH=1 to require a clean database (used by scripts/clean_smoke.sh).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
API="${API_BASE:-http://localhost:8000}"
# shellcheck source=scripts/lib/api_curl.sh
source "$ROOT/scripts/lib/api_curl.sh"
FIXTURE="$ROOT/apps/api/tests/fixtures/sample_invoice.pdf"
TMP_OUT="${GATE_TMP_DIR:-/var/tmp/opencode}/ll-smoke"
mkdir -p "$TMP_OUT"

if [ ! -f "$FIXTURE" ]; then
  echo "missing fixture: $FIXTURE (run: cd apps/api && uv run python ../../scripts/gen_fixtures.py)" >&2
  exit 1
fi

echo "== health"
api_curl -fsS "$API/health" | jq -e '.status == "ok"' >/dev/null
api_curl -fsS "$API/ready" | jq -e '.status == "ready"' >/dev/null

echo "== corrupt PDF fails cleanly; worker survives"
printf '%%PDF-1.7\n%%s\n' "this body is not a valid pdf $(head -c 120 /dev/zero | tr '\0' 'x')" > "$TMP_OUT/corrupt.pdf"
CORRUPT_RESP="$(api_curl -fsS -X POST "$API/api/v1/documents" -F "files=@$TMP_OUT/corrupt.pdf;type=application/pdf")"
CORRUPT_ID="$(echo "$CORRUPT_RESP" | jq -r '.documents[0].id // empty')"
if [ -z "$CORRUPT_ID" ]; then
  echo "corrupt upload did not return a document id: $CORRUPT_RESP" >&2
  exit 1
fi
CORRUPT_STATUS="queued"
for _ in $(seq 1 40); do
  CORRUPT_STATUS="$(api_curl -fsS "$API/api/v1/documents/$CORRUPT_ID/status" | jq -r '.status')"
  if [ "$CORRUPT_STATUS" = "failed" ]; then break; fi
  if [ "$CORRUPT_STATUS" = "completed" ]; then
    echo "corrupt PDF unexpectedly completed" >&2
    exit 1
  fi
  sleep 0.25
done
if [ "$CORRUPT_STATUS" != "failed" ]; then
  echo "corrupt PDF did not fail (status=$CORRUPT_STATUS)" >&2
  exit 1
fi
api_curl -fsS "$API/api/v1/documents/$CORRUPT_ID/status" \
  | jq -e '.error_code == "UNREADABLE_PDF" and (.error_message | length > 0)' >/dev/null

echo "== upload"
START_S=$(date +%s)
RESP="$(api_curl -fsS -X POST "$API/api/v1/documents" -F "files=@$FIXTURE;type=application/pdf")"
if [ "${EXPECT_FRESH:-0}" = "1" ]; then
  echo "$RESP" | jq -e '(.documents | length) == 1 and (.duplicates | length) == 0' >/dev/null
fi
DOC_ID="$(echo "$RESP" | jq -r '.documents[0].id // .duplicates[0].id // empty')"
if [ -z "$DOC_ID" ]; then
  echo "upload did not return a document id: $RESP" >&2
  exit 1
fi
if echo "$RESP" | jq -e '.documents | length == 0' >/dev/null; then
  echo "doc id: $DOC_ID (already ingested earlier — duplicate returned)"
else
  echo "doc id: $DOC_ID"
fi

echo "== poll status"
STATUS="queued"
for _ in $(seq 1 60); do
  STATUS="$(api_curl -fsS "$API/api/v1/documents/$DOC_ID/status" | jq -r '.status')"
  if [ "$STATUS" = "completed" ]; then break; fi
  if [ "$STATUS" = "failed" ]; then
    echo "document processing failed:" >&2
    api_curl -fsS "$API/api/v1/documents/$DOC_ID/status" | jq . >&2
    exit 1
  fi
  sleep 0.25
done
if [ "$STATUS" != "completed" ]; then
  echo "timeout waiting for completion (status=$STATUS)" >&2
  exit 1
fi
ELAPSED=$(( $(date +%s) - START_S ))
echo "processed in ${ELAPSED}s"
if [ "$ELAPSED" -gt 10 ]; then
  echo "processing too slow: ${ELAPSED}s (expected <= 10s)" >&2
  exit 1
fi

echo "== verify extraction"
api_curl -fsS "$API/api/v1/documents/$DOC_ID" > "$TMP_OUT/doc.json"
jq -e '
  .status == "completed"
  and .needs_review == false
  and .review_status == "auto_approved"
  and .invoice_number == "INV-2026-0042"
  and .supplier_name == "ACME SUPPLIES LTD"
  and .total == 1320
  and .currency == "USD"
  and .extraction.data.invoice_date == "2026-01-15"
  and .extraction.data.subtotal == 1200
  and .extraction.data.tax == 120
  and (.extraction.data.line_items | length) == 2
  and .extraction.data.line_items[0].description == "Widget A"
  and .extraction.data.line_items[0].amount == 1000
  and (.findings | length) == 0
  and (.extraction.evidence.invoice_number | length) == 1
  and (.extraction.evidence.currency | length) == 1
' "$TMP_OUT/doc.json" >/dev/null

echo "== duplicate upload returns existing document"
DUP_CODE="$(api_curl -sS -o "$TMP_OUT/dup.json" -w '%{http_code}' -X POST "$API/api/v1/documents" -F "files=@$FIXTURE;type=application/pdf")"
if [ "$DUP_CODE" != "200" ]; then echo "expected 200 for duplicate, got $DUP_CODE" >&2; exit 1; fi
jq -e --arg id "$DOC_ID" '.duplicates[0].id == $id and .duplicates[0].duplicate_of == $id and (.documents | length) == 0' "$TMP_OUT/dup.json" >/dev/null

echo "== unsupported type rejected"
BAD_CODE="$(api_curl -sS -o "$TMP_OUT/bad.json" -w '%{http_code}' -X POST "$API/api/v1/documents" -F "files=@$ROOT/README.md;filename=notes.txt;type=text/markdown")"
if [ "$BAD_CODE" != "415" ]; then echo "expected 415, got $BAD_CODE" >&2; exit 1; fi
jq -e '.error.code == "UNSUPPORTED_TYPE"' "$TMP_OUT/bad.json" >/dev/null

echo "SMOKE OK: $DOC_ID"
