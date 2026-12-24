#!/usr/bin/env bash
# Plan 8 walkthrough recorder: starts an isolated compose stack with the local llama.cpp
# server (hybrid extraction) and fastembed models when present, records the scripted
# walkthrough with Playwright, synthesizes narration (espeak-ng), assembles an H.264/AAC
# MP4 + poster with ffmpeg, and tears everything down.
#
# Outputs (default /var/tmp/opencode/p8-walkthrough/):
#   walkthrough.mp4, walkthrough-poster.jpg, timings.json, narration/, video/,
#   compose/compose.walkthrough.yml; log /var/tmp/opencode/p8-walkthrough.log
# Also copies the poster to docs/assets/walkthrough-poster.jpg for commit.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

OUT_DIR="${WALK_OUT_DIR:-/var/tmp/opencode/p8-walkthrough}"
LOG="${WALK_LOG:-/var/tmp/opencode/p8-walkthrough.log}"
NARR_DIR="$OUT_DIR/narration"
VIDEO_DIR="$OUT_DIR/video"
MP4="$OUT_DIR/walkthrough.mp4"
POSTER="$OUT_DIR/walkthrough-poster.jpg"
TMP_DIR="$OUT_DIR/compose"
TMP_PROJECT="ledgerlens-walkthrough"
API="${API_BASE:-http://127.0.0.1:8000}"
WEB="${WALK_BASE_URL:-http://127.0.0.1:8088}"
FASTEMBED_DIR="${LL_FASTEMBED_DIR:-$HOME/models/ledgerlens/fastembed}"

mkdir -p "$OUT_DIR" "$NARR_DIR" "$VIDEO_DIR" "$TMP_DIR" "$(dirname "$LOG")"
: > "$LOG"
exec > >(tee -a "$LOG") 2>&1

echo "== walkthrough start $(date -Iseconds)"

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
set -a
# shellcheck disable=SC1091
source deploy/.env
set +a

OVERRIDE="$TMP_DIR/compose.walkthrough.yml"
LLM_STARTED=0
STACK_STARTED=0

cleanup() {
  if [ "$STACK_STARTED" = "1" ]; then
    docker compose -p "$TMP_PROJECT" -f "$ROOT/deploy/docker-compose.yml" -f "$OVERRIDE" \
      down -v --remove-orphans >/dev/null 2>&1 || true
    STACK_STARTED=0
  fi
  if [ "$LLM_STARTED" = "1" ]; then
    bash "$ROOT/scripts/start_llm.sh" --stop >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

echo "== narration (espeak-ng)"
python3 "$ROOT/scripts/walkthrough_video.py" prepare --out "$NARR_DIR"

echo "== making sure no prior $TMP_PROJECT stack is running"
docker compose -p "$TMP_PROJECT" -f "$ROOT/deploy/docker-compose.yml" down -v --remove-orphans >/dev/null 2>&1 || true

EMBED_BLOCK=""
VOL_BLOCK=""
if [ -d "$FASTEMBED_DIR" ] && find "$FASTEMBED_DIR" -name '*.onnx' -print -quit | grep -q .; then
  EMBED_BLOCK="
      LL_EMBEDDINGS_CACHE_DIR: /models/fastembed
      LL_EMBEDDINGS_PROVIDER: fastembed
      LL_RERANKER_PROVIDER: fastembed"
  VOL_BLOCK="    volumes:
      - $FASTEMBED_DIR:/models/fastembed:ro"
else
  EMBED_BLOCK="
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical"
fi

cat > "$OVERRIDE" <<YAML
services:
  api:
    environment:
      LL_EXTRACTION_MODE: "auto"
      LL_STATS_CACHE_TTL_S: "0"$EMBED_BLOCK
$VOL_BLOCK
  worker:
    environment:
      LL_EXTRACTION_MODE: "auto"
      LL_LLM_QUEUE_ENABLED: "true"$EMBED_BLOCK
$VOL_BLOCK
  worker-llm:
    network_mode: host
    environment:
      LL_EXTRACTION_MODE: "auto"
      LL_LLM_QUEUE_ENABLED: "true"
      LL_DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-ledgerlens}:\${POSTGRES_PASSWORD}@127.0.0.1:5433/${POSTGRES_DB:-ledgerlens}
      LL_REDIS_URL: redis://127.0.0.1:6380/0
      LL_LLM_BASE_URL: http://127.0.0.1:8081/v1$EMBED_BLOCK
$VOL_BLOCK
YAML
chmod 600 "$OVERRIDE"

if ! curl -fsS --max-time 2 http://127.0.0.1:8081/health 2>/dev/null | grep -q ok; then
  echo "== starting local llama-server"
  bash "$ROOT/scripts/start_llm.sh"
  LLM_STARTED=1
  for _ in $(seq 1 180); do
    if curl -fsS --max-time 2 http://127.0.0.1:8081/health 2>/dev/null | grep -q ok; then break; fi
    sleep 1
  done
  curl -fsS --max-time 2 http://127.0.0.1:8081/health 2>/dev/null | grep -q ok || {
    echo "ERROR: llama-server did not become healthy" >&2
    exit 1
  }
fi
echo "== llama-server healthy: $(curl -fsS --max-time 2 http://127.0.0.1:8081/health)"

COMPOSE=(docker compose -p "$TMP_PROJECT" -f "$ROOT/deploy/docker-compose.yml" -f "$OVERRIDE")
echo "== starting isolated stack (api/worker/worker-llm/web + db/redis)"
# Mark started before `up` so the EXIT trap tears down a partially-started stack too.
STACK_STARTED=1
"${COMPOSE[@]}" up -d --build --wait db redis api worker worker-llm web

for _ in $(seq 1 120); do
  if curl -fsS --max-time 2 "$API/ready" 2>/dev/null | grep -q '"status":"ready"'; then break; fi
  sleep 1
done
curl -fsS --max-time 5 "$API/ready" | grep -q '"status":"ready"' || {
  echo "ERROR: API not ready: $(curl -fsS --max-time 5 "$API/ready" || true)" >&2
  exit 1
}
for _ in $(seq 1 60); do
  if curl -fsS --max-time 2 "$WEB/" >/dev/null 2>&1; then break; fi
  sleep 1
done
curl -fsS --max-time 5 "$WEB/" | grep -q 'id="root"' || {
  echo "ERROR: web not ready at $WEB" >&2
  exit 1
}
echo "== stack ready: API $API · web $WEB"

echo "== recording (Playwright, headless Chromium, 1440x900)"
(
  cd "$ROOT/apps/web"
  WALK_BASE_URL="$WEB" \
    WALK_EMAIL="$LL_ADMIN_EMAIL" \
    WALK_PASSWORD="$LL_ADMIN_PASSWORD" \
    WALK_NARRATION="$NARR_DIR/narration.json" \
    WALK_OUT_DIR="$OUT_DIR" \
    node scripts/walkthrough.mjs
)

echo "== assembling MP4 + poster (ffmpeg)"
python3 "$ROOT/scripts/walkthrough_video.py" assemble \
  --narration "$NARR_DIR/narration.json" \
  --timings "$OUT_DIR/timings.json" \
  --video-dir "$VIDEO_DIR" \
  --out "$MP4" \
  --poster "$POSTER"

cp "$POSTER" "$ROOT/docs/assets/walkthrough-poster.jpg"
ffprobe -v error -show_entries format=duration,size -of default=nw=1 "$MP4"
echo "WALKTHROUGH OK (video=$MP4, poster=$ROOT/docs/assets/walkthrough-poster.jpg)"
