#!/usr/bin/env bash
# Plan 6 benchmark: authenticated API p95 + 1,000-page digital end-to-end + OCR throughput.
# Starts a clean compose stack, runs both benches, writes eval/reports/perf-<stamp>.json,
# renders + verifies docs/BENCHMARKS.md against it, then tears the stack down.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

API="${API_BASE:-http://127.0.0.1:8000}"
STAMP="$(date +%Y%m%d-%H%M%S)"
TMP_DIR="${GATE_TMP_DIR:-/var/tmp/opencode}/p6-bench"
REPORT="$ROOT/eval/reports/perf-$STAMP.json"
LOG="${BENCH_LOG:-/var/tmp/opencode/p6-bench-$STAMP.log}"
mkdir -p "$TMP_DIR" "$ROOT/eval/reports" "$(dirname "$LOG")"

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
ADMIN_EMAIL="${LL_ADMIN_EMAIL:-admin@ledgerlens.local}"
ADMIN_PASSWORD="${LL_ADMIN_PASSWORD:-ledgerlens-admin}"

OVERRIDE="$TMP_DIR/compose.override.yml"
cat > "$OVERRIDE" <<'YAML'
services:
  api:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
      LL_STATS_CACHE_TTL_S: "0"
      # Load generation would trip the per-token limiter; rate limits are covered by
      # scripts/auth_smoke.sh and tests/test_security_observability.py.
      LL_RATE_LIMIT_ENABLED: "false"
  worker:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
  worker-llm:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
YAML
COMPOSE=(docker compose -f "$ROOT/deploy/docker-compose.yml" -f "$OVERRIDE")
cleanup() { "${COMPOSE[@]}" down --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT

{
  echo "== Plan 6 bench $STAMP"
  echo "== starting clean stack (extraction=never, embeddings=hash, reranker=lexical)"
  "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
  "${COMPOSE[@]}" up -d --build --wait db redis api worker >/dev/null

  for _ in $(seq 1 120); do
    if curl -fsS "$API/ready" | grep -q '"status":"ready"'; then break; fi
    sleep 1
  done
  curl -fsS "$API/ready" | grep -q '"status":"ready"' || {
    echo "API not ready: $(curl -fsS "$API/ready" || true)" >&2
    exit 1
  }

  ACCESS="$(curl -fsS -X POST "$API/api/v1/auth/login" -H 'Content-Type: application/json' \
    -d "$(jq -n --arg e "$ADMIN_EMAIL" --arg p "$ADMIN_PASSWORD" '{email:$e,password:$p}')" \
    | jq -r '.access_token // empty')"
  [ -n "$ACCESS" ] || { echo "admin login failed" >&2; exit 1; }
  TOKEN="$(curl -fsS -X POST "$API/api/v1/tokens" -H "Authorization: Bearer $ACCESS" \
    -H 'Content-Type: application/json' \
    -d "$(jq -n --arg n "bench-$STAMP" '{name:$n,scopes:["read","write"]}')" \
    | jq -r '.token // empty')"
  [ -n "$TOKEN" ] || { echo "API token creation failed" >&2; exit 1; }

  echo "== API benchmark (reads, search, upload ack, 1,000-page end-to-end)"
  (cd apps/api && uv run python ../../scripts/bench_api.py \
    --api "$API" --token "$TOKEN" --out "$TMP_DIR/api.json")

  echo "== OCR + in-process pipeline benchmark"
  (cd apps/api && LL_EXTRACTION_MODE=never LL_EMBEDDINGS_PROVIDER=hash \
    LL_RERANKER_PROVIDER=lexical uv run python ../../scripts/bench_ingest.py \
    > "$TMP_DIR/ingest.jsonl")
  grep -E '"benchmark"' "$TMP_DIR/ingest.jsonl" | tail -4

  cleanup

  echo "== render + verify benchmark report"
  python3 scripts/render_benchmarks.py \
    --api-report "$TMP_DIR/api.json" \
    --ingest-jsonl "$TMP_DIR/ingest.jsonl" \
    --out-report "$REPORT" \
    --doc "$ROOT/docs/BENCHMARKS.md"
  # Verify the rendered doc directly against the committed merged report artifact.
  python3 scripts/render_benchmarks.py \
    --report "$REPORT" \
    --doc "$ROOT/docs/BENCHMARKS.md" --check

  echo "BENCH OK ($REPORT)"
} 2>&1 | tee "$LOG"
