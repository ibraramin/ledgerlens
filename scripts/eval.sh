#!/usr/bin/env bash
# Plan 7 evaluation runner: isolated compose stack, API token auth, deterministic and
# hybrid passes, report merge, charts + docs check. Smoke is fast and uses no LLM.
#
# Usage:
#   bash scripts/eval.sh --suite smoke
#   bash scripts/eval.sh --suite all --llm
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

SUITE="all"
USE_LLM=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --suite) SUITE="${2:?--suite requires a value}"; shift 2 ;;
    --llm) USE_LLM=1; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
case "$SUITE" in
  smoke|public|synthetic|all) ;;
  *) echo "unsupported --suite: $SUITE (smoke|public|synthetic|all)" >&2; exit 2 ;;
esac

STAMP="$(date +%Y%m%d-%H%M%S)"
TMP_ROOT="${GATE_TMP_DIR:-/var/tmp/opencode}/p7-eval"
TMP_DIR="$TMP_ROOT/$SUITE-$STAMP"
LOG="${EVAL_LOG:-/var/tmp/opencode/p7-eval-$SUITE.log}"
REPORT_DIR="$ROOT/eval/reports/eval-$STAMP"
LATEST_REPORT="$ROOT/eval/reports/eval-latest.json"
CHARTS_DIR="$ROOT/docs/assets/eval"
EVAL_DOC="$ROOT/docs/EVALUATION.md"
SEARCH_QUERIES="$ROOT/eval/search_eval_synth.json"
API="${API_BASE:-http://127.0.0.1:8000}"
FASTEMBED_DIR="${LL_FASTEMBED_DIR:-$HOME/models/ledgerlens/fastembed}"

mkdir -p "$TMP_DIR" "$ROOT/eval/reports" "$(dirname "$LOG")"
exec > >(tee "$LOG") 2>&1

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
set -a
# shellcheck disable=SC1091
source "$ROOT/deploy/.env"
set +a
ADMIN_EMAIL="${LL_ADMIN_EMAIL:-admin@ledgerlens.local}"
ADMIN_PASSWORD="${LL_ADMIN_PASSWORD:?LL_ADMIN_PASSWORD missing}"
if [ -z "${POSTGRES_PASSWORD:-}" ]; then
  echo "POSTGRES_PASSWORD missing from deploy/.env" >&2
  exit 1
fi

STACK_STARTED=0
LLM_STARTED=0
CURRENT_COMPOSE=()

stop_stack() {
  if [ "$STACK_STARTED" = "1" ] && [ "${#CURRENT_COMPOSE[@]}" -gt 0 ]; then
    "${CURRENT_COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
    STACK_STARTED=0
  fi
}
cleanup() {
  stop_stack
  if [ "$LLM_STARTED" = "1" ]; then
    bash "$ROOT/scripts/start_llm.sh" --stop >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

ensure_llm() {
  if curl -fsS --max-time 2 http://127.0.0.1:8081/health 2>/dev/null | grep -q ok; then
    echo "== llama-server already running"
    return 0
  fi
  echo "== starting local llama-server"
  LLM_STARTED=1
  bash "$ROOT/scripts/start_llm.sh"
  for _ in $(seq 1 180); do
    if curl -fsS --max-time 2 http://127.0.0.1:8081/health 2>/dev/null | grep -q ok; then
      echo "== llama-server healthy"
      return 0
    fi
    sleep 1
  done
  echo "ERROR: llama-server did not become healthy" >&2
  exit 1
}

write_override() { # $1 = deterministic|hybrid
  local mode="$1"
  local override="$TMP_DIR/compose-$mode.yml"
  local extraction="never"
  local embedding_block=""
  local workerllm_net=""
  local workerllm_host_env=""
  if [ "$mode" = "hybrid" ]; then
    extraction="auto"
    workerllm_net="    network_mode: host"
    workerllm_host_env="
      LL_DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-ledgerlens}:${POSTGRES_PASSWORD}@127.0.0.1:5433/${POSTGRES_DB:-ledgerlens}
      LL_REDIS_URL: redis://127.0.0.1:6380/0
      LL_LLM_BASE_URL: http://127.0.0.1:8081/v1"
  fi
  if [ -d "$FASTEMBED_DIR" ] && find "$FASTEMBED_DIR" -name '*.onnx' -print -quit | grep -q .; then
    embedding_block="
      LL_EMBEDDINGS_CACHE_DIR: /models/fastembed
      LL_EMBEDDINGS_PROVIDER: fastembed
      LL_RERANKER_PROVIDER: fastembed"
    local volumes_block="    volumes:
      - $FASTEMBED_DIR:/models/fastembed:ro"
  else
    embedding_block="
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical"
    local volumes_block=""
  fi
  cat > "$override" <<YAML
services:
  api:
    environment:
      LL_EXTRACTION_MODE: "$extraction"
      LL_RATE_LIMIT_ENABLED: "false"
      LL_STATS_CACHE_TTL_S: "0"
      LL_OCR_PREPROCESS: "${LL_OCR_PREPROCESS:-true}"
      LL_LLM_QUEUE_ENABLED: "true"$embedding_block
$volumes_block
  worker:
    environment:
      LL_EXTRACTION_MODE: "$extraction"
      LL_RATE_LIMIT_ENABLED: "false"
      LL_OCR_PREPROCESS: "${LL_OCR_PREPROCESS:-true}"
      LL_LLM_QUEUE_ENABLED: "true"$embedding_block
$volumes_block
  worker-llm:
$workerllm_net
    environment:
      LL_EXTRACTION_MODE: "$extraction"
      LL_RATE_LIMIT_ENABLED: "false"
      LL_LLM_QUEUE_ENABLED: "true"$embedding_block$workerllm_host_env
$volumes_block
YAML
  echo "$override"
}

start_stack() { # $1 = deterministic|hybrid
  local mode="$1"
  local override
  override="$(write_override "$mode")"
  CURRENT_COMPOSE=(docker compose -p ledgerlens-eval -f "$ROOT/deploy/docker-compose.yml" -f "$override")
  if [ "$mode" = "hybrid" ]; then
    ensure_llm
  fi
  echo "== starting isolated eval stack (mode=$mode)"
  "${CURRENT_COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
  local services=(db redis api worker)
  if [ "$mode" = "hybrid" ]; then
    services+=(worker-llm)
  fi
  STACK_STARTED=1
  "${CURRENT_COMPOSE[@]}" up -d --build --wait "${services[@]}"
  for _ in $(seq 1 120); do
    if curl -fsS "$API/ready" | grep -q '"status":"ready"'; then
      break
    fi
    sleep 1
  done
  curl -fsS "$API/ready" | grep -q '"status":"ready"' || {
    echo "API not ready: $(curl -fsS "$API/ready" || true)" >&2
    exit 1
  }
  echo "== eval stack ready: $(curl -fsS "$API/health")"
}

make_token() { # $1 = mode
  local mode="$1"
  local access token
  access="$(curl -fsS -X POST "$API/api/v1/auth/login" -H 'Content-Type: application/json' \
    -d "$(jq -n --arg e "$ADMIN_EMAIL" --arg p "$ADMIN_PASSWORD" '{email:$e,password:$p}')" \
    | jq -r '.access_token // empty')"
  [ -n "$access" ] || { echo "admin login failed" >&2; exit 1; }
  token="$(curl -fsS -X POST "$API/api/v1/tokens" -H "Authorization: Bearer $access" \
    -H 'Content-Type: application/json' \
    -d "$(jq -n --arg n "eval-$mode-$STAMP" '{name:$n,scopes:["read","write"]}')" \
    | jq -r '.token // empty')"
  [ -n "$token" ] || { echo "API token creation failed" >&2; exit 1; }
  printf '%s' "$token"
}

run_pass() { # $1 = deterministic|hybrid, $2 = raw output path, $3 = extra args
  local mode="$1" out="$2" extra="${3:-}"
  start_stack "$mode"
  local token
  token="$(make_token "$mode")"
  if [ "$mode" = "hybrid" ]; then
    # shellcheck disable=SC2086
    LL_EVAL_TOKEN="$token" uv run --project "$ROOT/apps/api" python -m eval.harness run \
      --suite all --mode hybrid --api "$API" \
      --hybrid-sample --out "$out" --timeout 900 --batch-prefix "eval-$STAMP-hybrid" $extra
  else
    # shellcheck disable=SC2086
    LL_EVAL_TOKEN="$token" uv run --project "$ROOT/apps/api" python -m eval.harness run \
      --suite "$SUITE" --mode deterministic --api "$API" \
      --out "$out" --timeout 900 --batch-prefix "eval-$STAMP-det" $extra
  fi
  stop_stack
}

echo "== Plan 7 eval suite=$SUITE llm=$USE_LLM stamp=$STAMP"
DET_RAW="$TMP_DIR/deterministic-raw.json"
HYB_RAW="$TMP_DIR/hybrid-raw.json"

if [ "$SUITE" = "smoke" ]; then
  run_pass deterministic "$DET_RAW"
  uv run --project "$ROOT/apps/api" python -m eval.harness merge \
    --deterministic "$DET_RAW" --out "$TMP_DIR/smoke-report.json" \
    --summary "$TMP_DIR/smoke-summary.md"
  echo "== EVAL SMOKE OK ($TMP_DIR/smoke-report.json)"
  echo "== smoke log: $LOG"
  exit 0
elif [ "$SUITE" = "all" ] && [ "$USE_LLM" = "1" ]; then
  run_pass deterministic "$DET_RAW" "--search-queries $SEARCH_QUERIES"
  run_pass hybrid "$HYB_RAW"
  mkdir -p "$REPORT_DIR" "$CHARTS_DIR"
  uv run --project "$ROOT/apps/api" python -m eval.harness merge \
    --deterministic "$DET_RAW" --hybrid "$HYB_RAW" \
    --out "$REPORT_DIR/report.json" --latest "$LATEST_REPORT" \
    --summary "$REPORT_DIR/summary.md" --charts-dir "$CHARTS_DIR" \
    --doc "$EVAL_DOC"
  uv run --project "$ROOT/apps/api" python -m eval.harness --check-report \
    "$LATEST_REPORT" --doc "$EVAL_DOC"
  echo "== OCR preprocess ablation (30 synthetic scanned docs)"
  (cd "$ROOT/apps/api" && uv run python ../../scripts/preprocess_ablation.py >/dev/null)
  echo "== EVAL FULL OK ($REPORT_DIR/report.json)"
  echo "== full log: $LOG"
  exit 0
else
  run_pass deterministic "$DET_RAW"
  uv run --project "$ROOT/apps/api" python -m eval.harness merge \
    --deterministic "$DET_RAW" --out "$TMP_DIR/report.json" \
    --summary "$TMP_DIR/summary.md"
  echo "== EVAL OK suite=$SUITE ($TMP_DIR/report.json)"
  echo "== log: $LOG"
  exit 0
fi
