#!/usr/bin/env bash
# End-to-end format matrix + hostile corpus smoke test against a clean compose stack.
# Self-contained: wipes volumes, builds/starts the stack, uploads every supported format
# (PDF, scanned PDF, PNG, JPG, TIFF, multi-page, XLSX, XLS, CSV flat/table), the hostile
# corpus, and API boundary checks, then tears the stack down. Exits non-zero on mismatch.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

API="${API_BASE:-http://localhost:8000}"
# shellcheck source=scripts/lib/api_curl.sh
source "$ROOT/scripts/lib/api_curl.sh"
FIX="$ROOT/apps/api/tests/fixtures"
HOSTILE="$FIX/hostile"
TMP_OUT="${GATE_TMP_DIR:-/var/tmp/opencode}/ll-smoke-formats"
mkdir -p "$TMP_OUT"

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
# P2 format-matrix regression: keep the deterministic tier only (no LLM dependency).
export LL_EXTRACTION_MODE="${LL_EXTRACTION_MODE:-never}"
COMPOSE=(docker compose -f deploy/docker-compose.yml)
cleanup() { "${COMPOSE[@]}" down >/dev/null 2>&1 || true; }
trap cleanup EXIT

"${COMPOSE[@]}" down -v >/dev/null 2>&1 || true
"${COMPOSE[@]}" up -d --build --wait

echo "== health/ready"
api_curl -fsS "$API/health" | jq -e '.status == "ok"' >/dev/null
api_curl -fsS "$API/ready" | jq -e '.status == "ready"' >/dev/null

upload_file() { # $1 path, optional $2 filename -> stdout JSON body
  local path="$1"
  local name="${2:-$(basename "$path")}"
  api_curl -fsS -X POST "$API/api/v1/documents" -F "files=@$path;filename=$name"
}

wait_terminal() { # $1 document id -> stdout terminal status JSON
  local id="$1" body st
  for _ in $(seq 1 160); do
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

expect_failure() { # $1 path, $2 expected error_code
  local resp id status_json code
  resp="$(upload_file "$1")"
  id="$(echo "$resp" | jq -r '.documents[0].id // empty')"
  if [ -z "$id" ]; then echo "upload failed for $1: $resp" >&2; exit 1; fi
  status_json="$(wait_terminal "$id")"
  code="$(echo "$status_json" | jq -r '.error_code')"
  if [ "$(echo "$status_json" | jq -r '.status')" != "failed" ]; then
    echo "expected failed for $(basename "$1"), got: $status_json" >&2
    exit 1
  fi
  if [ "$code" != "$2" ]; then
    echo "expected $2 for $(basename "$1"), got $code" >&2
    exit 1
  fi
  echo "hostile OK: $(basename "$1") -> $code"
}

upload_completed() { # $1 path -> stdout detail JSON (asserts status completed)
  local resp id status_json detail
  resp="$(upload_file "$1")"
  id="$(echo "$resp" | jq -r '.documents[0].id // empty')"
  if [ -z "$id" ]; then echo "upload failed for $1: $resp" >&2; exit 1; fi
  status_json="$(wait_terminal "$id")"
  if [ "$(echo "$status_json" | jq -r '.status')" != "completed" ]; then
    echo "expected completed for $(basename "$1"), got: $status_json" >&2
    exit 1
  fi
  detail="$(api_curl -fsS "$API/api/v1/documents/$id")"
  echo "$detail"
}

echo "== hostile corpus (structured failures; worker must survive)"
expect_failure "$HOSTILE/truncated.pdf" "UNREADABLE_PDF"
expect_failure "$HOSTILE/encrypted.pdf" "ENCRYPTED_PDF"
expect_failure "$HOSTILE/corrupt.xlsx" "CORRUPT_FILE"
expect_failure "$HOSTILE/corrupt.xls" "CORRUPT_FILE"
expect_failure "$HOSTILE/corrupt.png" "CORRUPT_FILE"
expect_failure "$HOSTILE/image_bomb.png" "IMAGE_TOO_LARGE"
expect_failure "$HOSTILE/zip_bomb.xlsx" "SHEET_LIMIT"
expect_failure "$HOSTILE/too_many_pages.pdf" "FILE_TOO_LARGE"
expect_failure "$HOSTILE/blank.xlsx" "NO_TEXT_FOUND"
expect_failure "$HOSTILE/bad_encoding.csv" "UNSUPPORTED_ENCODING"
expect_failure "$HOSTILE/blank.png" "NO_TEXT_FOUND"

echo "== API boundary checks"
UNSUP_CODE="$(api_curl -sS -o "$TMP_OUT/unsup.json" -w '%{http_code}' -X POST "$API/api/v1/documents" \
  -F "files=@$ROOT/README.md;filename=notes.txt;type=text/plain")"
if [ "$UNSUP_CODE" != "415" ]; then echo "expected 415 for unsupported type, got $UNSUP_CODE" >&2; exit 1; fi
jq -e '.error.code == "UNSUPPORTED_TYPE"' "$TMP_OUT/unsup.json" >/dev/null

MAGIC_CODE="$(api_curl -sS -o "$TMP_OUT/magic.json" -w '%{http_code}' -X POST "$API/api/v1/documents" \
  -F "files=@$FIX/sample_invoice.pdf;filename=disguised.csv;type=text/csv")"
if [ "$MAGIC_CODE" != "415" ]; then echo "expected 415 for magic mismatch, got $MAGIC_CODE" >&2; exit 1; fi
jq -e '.error.code == "MAGIC_MISMATCH"' "$TMP_OUT/magic.json" >/dev/null

: > "$TMP_OUT/empty.csv"
EMPTY_CODE="$(api_curl -sS -o "$TMP_OUT/empty.json" -w '%{http_code}' -X POST "$API/api/v1/documents" \
  -F "files=@$TMP_OUT/empty.csv;filename=empty.csv;type=text/csv")"
if [ "$EMPTY_CODE" != "422" ]; then echo "expected 422 for empty file, got $EMPTY_CODE" >&2; exit 1; fi
jq -e '.error.code == "EMPTY_FILE"' "$TMP_OUT/empty.json" >/dev/null
echo "API boundary checks OK"

echo "== valid format matrix"
D="$(upload_completed "$FIX/sample_invoice.pdf")"
echo "$D" | jq -e '.extraction.data.invoice_number == "INV-2026-0042" and .extraction.data.total == 1320
  and .needs_review == false and (.findings | length) == 0 and .ocr_used == false
  and .has_text_layer == true and .page_count == 1 and .doc_type == "invoice"' >/dev/null
echo "digital PDF OK"

D="$(upload_completed "$FIX/multi_page.pdf")"
echo "$D" | jq -e '.page_count == 2 and .ocr_used == false and .ocr_pages == 0 and .has_text_layer == true
  and .extraction.data.total == 1320 and .status == "completed"' >/dev/null
echo "multi-page digital PDF OK"

D="$(upload_completed "$FIX/scanned_invoice.pdf")"
# Same invoice number as the earlier digital fixture -> Plan-3 DUPLICATE_INVOICE finding.
echo "$D" | jq -e '.doc_type == "invoice" and .ocr_used == true and .ocr_pages == 1
  and .has_text_layer == false and .page_count == 1 and .quality_score > 0.8
  and .extraction.data.invoice_number == "INV-2026-0042" and .extraction.data.total == 1320
  and .needs_review == true
  and any(.findings[]; .rule_code == "DUPLICATE_INVOICE" and .blocks_auto_approval)' >/dev/null
echo "scanned PDF (OCR, duplicate of digital fixture flagged) OK"

for img in scanned_invoice.png scanned_invoice.jpg exif_rotated.jpg; do
  D="$(upload_completed "$FIX/$img")"
  echo "$D" | jq -e '.doc_type == "invoice" and .ocr_used == true and .ocr_pages == 1
    and .page_count == 1 and .extraction.data.invoice_number == "INV-2026-0042"
    and .extraction.data.total == 1320' >/dev/null
  echo "image $img (OCR) OK"
done

D="$(upload_completed "$FIX/multi_page_scanned.tiff")"
echo "$D" | jq -e '.page_count == 2 and .ocr_pages == 2 and .ocr_used == true
  and .extraction.data.invoice_number == "INV-2026-0042" and .extraction.data.total == 1320' >/dev/null
echo "multi-page TIFF (OCR) OK"

D="$(upload_completed "$FIX/invoice_two_sheet.xlsx")"
echo "$D" | jq -e '.sheet_count == 2 and .page_count == null and .doc_type == "spreadsheet_invoice"
  and .extraction.data.invoice_number == "INV-XLSX-0001" and .extraction.data.supplier_name == "Northwind Traders Ltd"
  and .extraction.data.total == 1760 and (.extraction.data.line_items | length) == 2' >/dev/null
echo "XLSX 2-sheet OK"

D="$(upload_completed "$FIX/invoice_table.xls")"
echo "$D" | jq -e '.sheet_count == 1 and .page_count == null and .doc_type == "spreadsheet_invoice"
  and .extraction.data.invoice_number == "INV-XLS-0002" and .extraction.data.total == 165
  and (.extraction.data.line_items | length) == 2' >/dev/null
echo "XLS OK"

D="$(upload_completed "$FIX/flat_invoices.csv")"
echo "$D" | jq -e '.sheet_count == 1 and .doc_type == "spreadsheet_invoice" and (.records | length) == 3
  and .records[0].extraction.data.invoice_number == "INV-CSV-1001" and .records[0].extraction.data.total == 110
  and .records[2].extraction.data.invoice_number == "INV-CSV-1003" and .records[2].extraction.data.total == 330
  and .extraction.data.total == 110' >/dev/null
echo "CSV flat multi-record OK"

D="$(upload_completed "$FIX/invoice_kv_table.csv")"
echo "$D" | jq -e '.extraction.data.invoice_number == "INV-CSV-2001" and .extraction.data.total == 110
  and .extraction.data.currency == "USD" and (.extraction.data.line_items | length) == 2' >/dev/null
echo "CSV key/value + table OK"

echo "== duplicate upload returns existing document"
DUP_CODE="$(api_curl -sS -o "$TMP_OUT/dup.json" -w '%{http_code}' -X POST "$API/api/v1/documents" \
  -F "files=@$FIX/flat_invoices.csv;type=text/csv")"
if [ "$DUP_CODE" != "200" ]; then echo "expected 200 for duplicate, got $DUP_CODE" >&2; exit 1; fi
jq -e '.documents == [] and (.duplicates | length) == 1
  and .duplicates[0].duplicate_of == .duplicates[0].id' "$TMP_OUT/dup.json" >/dev/null
echo "duplicate OK"

echo "== worker/API healthy after full run"
api_curl -fsS "$API/health" | jq -e '.status == "ok"' >/dev/null
api_curl -fsS "$API/ready" | jq -e '.status == "ready"' >/dev/null
echo "SMOKE-FORMATS OK"
