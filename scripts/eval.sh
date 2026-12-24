#!/usr/bin/env bash
# Evaluation runner: isolated compose stack, API token auth, deterministic and hybrid
# passes, report merge, charts + docs check. Smoke is fast and uses no LLM.
#
# Usage:
#   bash scripts/eval.sh --suite smoke
#   bash scripts/eval.sh --suite all --llm
#   bash scripts/eval.sh --suite all --cloud-llm --out /path/raw.json   (hybrid sample, cloud LLM)
#   bash scripts/eval.sh --suite all --corpus sroie,synthetic --scanned-only --ocr-pass
#
# v1.1 pass options:
#   --cloud-llm         hybrid pass on the pre-registered 180-doc sample against the
#                       OpenAI-compatible endpoint in LL_LLM_BASE_URL (no local llama-server)
#   --ocr-pass          deterministic pass with the doc worker on host networking so OCR
#                       engines can reach host vision servers (LL_OCR_* env)
#   --corpus LIST       comma-separated subset filter (cord,sroie,synth,confbench,synthetic)
#   --docs LIST         comma-separated document IDs to keep
#   --scanned-only      synthetic scanned/degraded invoices only (public subsets unchanged)
#   --limit N           keep the first N selected documents
#   --label NAME        output/batch label (safe chars: A-Z a-z 0-9 . _ -)
#   --out PATH          raw JSON output path for --cloud-llm/--ocr-pass
#   --dry-run           validate env/flags and print a redacted plan; start nothing
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

SUITE="all"
USE_LLM=0
CLOUD_LLM=0
OCR_PASS=0
DRY_RUN=0
CORPUS=""
DOCS=""
SCANNED_ONLY=0
LIMIT=""
LABEL=""
OUT=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --suite) SUITE="${2:?--suite requires a value}"; shift 2 ;;
    --llm) USE_LLM=1; shift ;;
    --cloud-llm) CLOUD_LLM=1; shift ;;
    --ocr-pass) OCR_PASS=1; shift ;;
    --corpus) CORPUS="${2:?--corpus requires a value}"; shift 2 ;;
    --docs) DOCS="${2:?--docs requires a value}"; shift 2 ;;
    --scanned-only) SCANNED_ONLY=1; shift ;;
    --limit) LIMIT="${2:?--limit requires a value}"; shift 2 ;;
    --label) LABEL="${2:?--label requires a value}"; shift 2 ;;
    --out) OUT="${2:?--out requires a value}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
case "$SUITE" in
  smoke|public|synthetic|all) ;;
  *) echo "unsupported --suite: $SUITE (smoke|public|synthetic|all)" >&2; exit 2 ;;
esac
if [ "$CLOUD_LLM" = "1" ] && [ "$OCR_PASS" = "1" ]; then
  echo "ERROR: --cloud-llm and --ocr-pass are mutually exclusive" >&2; exit 2
fi
if [ "$CLOUD_LLM" = "1" ] && [ "$USE_LLM" = "1" ]; then
  echo "ERROR: --cloud-llm cannot be combined with --llm (local llama-server)" >&2; exit 2
fi
if [ "$OCR_PASS" = "1" ] && [ "$USE_LLM" = "1" ]; then
  echo "ERROR: --ocr-pass cannot be combined with --llm (local llama-server)" >&2; exit 2
fi
if [ -n "$LIMIT" ]; then
  case "$LIMIT" in ''|*[!0-9]*) echo "ERROR: --limit must be a positive integer" >&2; exit 2 ;; esac
  [ "$LIMIT" -gt 0 ] || { echo "ERROR: --limit must be a positive integer" >&2; exit 2; }
fi
if [ -n "$LABEL" ]; then
  case "$LABEL" in *[!A-Za-z0-9._-]*) echo "ERROR: --label may only contain A-Z a-z 0-9 . _ -" >&2; exit 2 ;; esac
fi
if [ -n "$CORPUS" ]; then
  IFS=',' read -r -a _corpus_parts <<< "$CORPUS"
  for _part in "${_corpus_parts[@]}"; do
    case "$_part" in
      cord|sroie|synth|confbench|synthetic) ;;
      *) echo "ERROR: unsupported --corpus value '$_part' (cord|sroie|synth|confbench|synthetic)" >&2; exit 2 ;;
    esac
  done
fi
if [ -n "$DOCS" ]; then
  IFS=',' read -r -a _doc_parts <<< "$DOCS"
  for _part in "${_doc_parts[@]}"; do
    [ -n "$_part" ] || { echo "ERROR: --docs contains an empty ID" >&2; exit 2; }
    case "$_part" in *[!A-Za-z0-9._:-]*) echo "ERROR: --docs contains an invalid document ID" >&2; exit 2 ;; esac
  done
fi

STAMP="$(date +%Y%m%d-%H%M%S)"
TMP_ROOT="${GATE_TMP_DIR:-/var/tmp/opencode}/p7-eval"
TMP_DIR="$TMP_ROOT/$SUITE-$STAMP"
if [ "$CLOUD_LLM" = "1" ] || [ "$OCR_PASS" = "1" ]; then
  DEFAULT_LOG="/var/tmp/opencode/v11-eval-$SUITE.log"
else
  DEFAULT_LOG="/var/tmp/opencode/p7-eval-$SUITE.log"
fi
LOG="${EVAL_LOG:-$DEFAULT_LOG}"
REPORT_DIR="$ROOT/eval/reports/eval-$STAMP"
LATEST_REPORT="$ROOT/eval/reports/eval-latest.json"
CHARTS_DIR="$ROOT/docs/assets/eval"
EVAL_DOC="$ROOT/docs/EVALUATION.md"
SEARCH_QUERIES="$ROOT/eval/search_eval_synth.json"
API="${API_BASE:-http://127.0.0.1:8000}"
FASTEMBED_DIR="${LL_FASTEMBED_DIR:-$HOME/models/ledgerlens/fastembed}"

ENV_FILE="${LL_EVAL_ENV_FILE:-$ROOT/deploy/.env}"
if [ "$ENV_FILE" = "$ROOT/deploy/.env" ]; then
  # shellcheck source=scripts/lib/ensure_env.sh
  source "$ROOT/scripts/lib/ensure_env.sh"
fi
if [ ! -f "$ENV_FILE" ]; then
  echo "ERROR: env file not found: $ENV_FILE" >&2
  exit 1
fi
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
ADMIN_EMAIL="${LL_ADMIN_EMAIL:-admin@ledgerlens.local}"
ADMIN_PASSWORD="${LL_ADMIN_PASSWORD:?LL_ADMIN_PASSWORD missing}"
if [ -z "${POSTGRES_PASSWORD:-}" ]; then
  echo "POSTGRES_PASSWORD missing from deploy/.env" >&2
  exit 1
fi

V11_MODE=""
if [ "$CLOUD_LLM" = "1" ]; then V11_MODE="cloud-llm"; fi
if [ "$OCR_PASS" = "1" ]; then V11_MODE="ocr"; fi
if [ -n "$V11_MODE" ]; then
  # shellcheck source=scripts/lib/v11_preflight.sh
  source "$ROOT/scripts/lib/v11_preflight.sh"
  if [ "$V11_MODE" = "cloud-llm" ]; then
    v11_check_cloud_llm_env || exit $?
  else
    v11_check_ocr_env || exit $?
  fi
fi
if [ "$DRY_RUN" = "1" ]; then
  if [ -n "$V11_MODE" ]; then
    v11_dry_run_summary "$V11_MODE"
    echo "filters: corpus=${CORPUS:-none} docs=${DOCS:-none} scanned_only=$SCANNED_ONLY limit=${LIMIT:-none}"
    echo "label=${LABEL:-default} out=${OUT:-<tmp>/<pass>-raw.json}"
  else
    echo "== DRY RUN legacy suite=$SUITE llm=$USE_LLM (no containers started)"
  fi
  exit 0
fi

mkdir -p "$TMP_DIR" "$ROOT/eval/reports" "$(dirname "$LOG")"
exec > >(tee "$LOG") 2>&1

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
  if [ -n "${TMP_DIR:-}" ]; then
    rm -f "$TMP_DIR"/compose-*.yml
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

write_override() { # $1 = deterministic|hybrid|cloud|ocr
  local mode="$1"
  local override="$TMP_DIR/compose-$mode.yml"
  local extraction="never"
  local embedding_block=""
  local volumes_block=""
  local worker_net=""
  local worker_host_env=""
  local workerllm_net=""
  local workerllm_host_env=""
  local host_env="
      LL_DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-ledgerlens}:\${POSTGRES_PASSWORD}@127.0.0.1:5433/${POSTGRES_DB:-ledgerlens}
      LL_REDIS_URL: redis://127.0.0.1:6380/0"
  case "$mode" in
    deterministic)
      extraction="never"
      ;;
    hybrid)
      extraction="auto"
      workerllm_net="    network_mode: host"
      workerllm_host_env="$host_env
      LL_LLM_BASE_URL: http://127.0.0.1:8081/v1"
      ;;
    cloud)
      extraction="auto"
      workerllm_net="    network_mode: host"
      workerllm_host_env="$host_env"
      ;;
    ocr)
      extraction="never"
      worker_net="    network_mode: host"
      worker_host_env="$host_env"
      ;;
  esac
  if [ -d "$FASTEMBED_DIR" ] && find "$FASTEMBED_DIR" -name '*.onnx' -print -quit | grep -q .; then
    embedding_block="
      LL_EMBEDDINGS_CACHE_DIR: /models/fastembed
      LL_EMBEDDINGS_PROVIDER: fastembed
      LL_RERANKER_PROVIDER: fastembed"
    volumes_block="    volumes:
      - $FASTEMBED_DIR:/models/fastembed:ro"
  else
    embedding_block="
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical"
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
$worker_net
    environment:
      LL_EXTRACTION_MODE: "$extraction"
      LL_RATE_LIMIT_ENABLED: "false"
      LL_OCR_PREPROCESS: "${LL_OCR_PREPROCESS:-true}"
      LL_LLM_QUEUE_ENABLED: "true"$embedding_block$worker_host_env
$volumes_block
  worker-llm:
$workerllm_net
    environment:
      LL_EXTRACTION_MODE: "$extraction"
      LL_RATE_LIMIT_ENABLED: "false"
      LL_LLM_QUEUE_ENABLED: "true"$embedding_block$workerllm_host_env
$volumes_block
YAML
  chmod 600 "$override"
  echo "$override"
}

start_stack() { # $1 = deterministic|hybrid|cloud|ocr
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
  case "$mode" in
    hybrid|cloud) services+=(worker-llm) ;;
  esac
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

FILTER_ARGS=""
[ -n "$CORPUS" ] && FILTER_ARGS="$FILTER_ARGS --corpus $CORPUS"
[ -n "$DOCS" ] && FILTER_ARGS="$FILTER_ARGS --docs $DOCS"
[ "$SCANNED_ONLY" = "1" ] && FILTER_ARGS="$FILTER_ARGS --scanned-only"
[ -n "$LIMIT" ] && FILTER_ARGS="$FILTER_ARGS --limit $LIMIT"

run_pass() { # $1 = deterministic|hybrid, $2 = raw output path, $3 = extra args
  local mode="$1" out="$2" extra="${3:-} $FILTER_ARGS"
  start_stack "$mode"
  local token
  token="$(make_token "$mode")"
  if [ "$mode" = "hybrid" ]; then
    # shellcheck disable=SC2086
    LL_EVAL_TOKEN="$token" uv run --project "$ROOT/apps/api" python -m eval.harness run \
      --suite "$SUITE" --mode hybrid --api "$API" \
      --hybrid-sample --out "$out" --timeout 900 --batch-prefix "eval-$STAMP-hybrid" $extra
  else
    # shellcheck disable=SC2086
    LL_EVAL_TOKEN="$token" uv run --project "$ROOT/apps/api" python -m eval.harness run \
      --suite "$SUITE" --mode deterministic --api "$API" \
      --out "$out" --timeout 900 --batch-prefix "eval-$STAMP-det" $extra
  fi
  stop_stack
}

run_v11_pass() { # $1 = cloud|ocr
  local kind="$1"
  local label="${LABEL:-$kind}"
  local out="$OUT"
  if [ -z "$out" ]; then
    if [ "$kind" = "cloud" ]; then
      out="$TMP_DIR/hybrid-cloud-$label-raw.json"
    else
      out="$TMP_DIR/deterministic-ocr-$label-raw.json"
    fi
  fi
  mkdir -p "$(dirname "$out")"
  start_stack "$kind"
  local token
  token="$(make_token "$kind")"
  local args=()
  if [ "$kind" = "cloud" ]; then
    args=(run --suite "$SUITE" --mode hybrid --api "$API" --hybrid-sample)
  else
    args=(run --suite "$SUITE" --mode deterministic --api "$API")
  fi
  args+=(--out "$out" --timeout 900 --batch-prefix "eval-$STAMP-$kind-$label")
  [ -n "$CORPUS" ] && args+=(--corpus "$CORPUS")
  [ -n "$DOCS" ] && args+=(--docs "$DOCS")
  [ "$SCANNED_ONLY" = "1" ] && args+=(--scanned-only)
  [ -n "$LIMIT" ] && args+=(--limit "$LIMIT")
  local rc=0
  LL_EVAL_TOKEN="$token" uv run --project "$ROOT/apps/api" python -m eval.harness "${args[@]}" || rc=$?
  stop_stack
  if [ "$rc" -ne 0 ]; then
    return "$rc"
  fi
  echo "== EVAL V11 PASS OK kind=$kind label=$label ($out)"
}

echo "== Plan 7 eval suite=$SUITE llm=$USE_LLM cloud_llm=$CLOUD_LLM ocr_pass=$OCR_PASS stamp=$STAMP"
DET_RAW="$TMP_DIR/deterministic-raw.json"
HYB_RAW="$TMP_DIR/hybrid-raw.json"

if [ "$CLOUD_LLM" = "1" ] || [ "$OCR_PASS" = "1" ]; then
  if [ "$CLOUD_LLM" = "1" ]; then
    run_v11_pass cloud
  else
    run_v11_pass ocr
  fi
  echo "== log: $LOG"
  exit 0
elif [ "$SUITE" = "smoke" ]; then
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
