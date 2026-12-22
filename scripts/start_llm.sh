#!/usr/bin/env bash
# Start/stop the local llama.cpp server (host-native, CUDA when available) for Tier-B
# extraction. Idempotent: if the health endpoint already answers, nothing is started.
#
# Usage: scripts/start_llm.sh [--stop]
# Env:   LL_MODELS_DIR, LL_LLM_HOST, LL_LLM_PORT, LL_LLM_NGL, LL_LLM_CTX
set -euo pipefail

MODELS_DIR="${LL_MODELS_DIR:-$HOME/models/ledgerlens}"
LLAMA_DIR="$MODELS_DIR/llama.cpp"
GGUF="${LL_GGUF_PATH:-$MODELS_DIR/gguf/Qwen3-4B-Instruct-2507-Q4_K_M.gguf}"
HOST="${LL_LLM_HOST:-127.0.0.1}"
PORT="${LL_LLM_PORT:-8081}"
HEALTH_URL="http://${HOST}:${PORT}/health"
PID_FILE="${LL_LLM_PID_FILE:-/var/tmp/opencode/ledgerlens-llama-server.pid}"
LOG_FILE="${LL_LLM_LOG:-/var/tmp/opencode/ledgerlens-llama-server.log}"
mkdir -p "$(dirname "$PID_FILE")" "$(dirname "$LOG_FILE")"

if [ "${1:-}" = "--stop" ]; then
  if [ -f "$PID_FILE" ]; then
    PID="$(cat "$PID_FILE")"
    if kill -0 "$PID" 2>/dev/null; then
      kill "$PID" 2>/dev/null || true
      for _ in $(seq 1 30); do
        kill -0 "$PID" 2>/dev/null || break
        sleep 0.2
      done
    fi
    rm -f "$PID_FILE"
  fi
  echo "llama-server stopped"
  exit 0
fi

if curl -fsS --max-time 2 "$HEALTH_URL" 2>/dev/null | grep -q ok; then
  echo "llama-server already running on ${HOST}:${PORT}"
  exit 0
fi

SERVER_BIN="$(cat "$LLAMA_DIR/.server_path" 2>/dev/null || true)"
if [ -z "$SERVER_BIN" ] || [ ! -x "$SERVER_BIN" ]; then
  echo "ERROR: llama-server not installed under $LLAMA_DIR (run scripts/setup_models.sh)" >&2
  exit 1
fi
if [ ! -f "$GGUF" ]; then
  echo "ERROR: model file missing: $GGUF (run scripts/setup_models.sh)" >&2
  exit 1
fi

# CUDA runtime libs ship in a sibling directory; the binary's RUNPATH only covers $ORIGIN.
CUDART_DIR="$(find "$LLAMA_DIR" -maxdepth 1 -type d -name 'cudart-*' | head -n 1 || true)"
if [ -n "$CUDART_DIR" ]; then
  export LD_LIBRARY_PATH="${CUDART_DIR}:${LD_LIBRARY_PATH:-}"
fi

setsid "$SERVER_BIN" \
  -m "$GGUF" \
  --host "$HOST" \
  --port "$PORT" \
  -ngl "${LL_LLM_NGL:-99}" \
  -c "${LL_LLM_CTX:-4096}" \
  -fa on \
  --jinja \
  -np 1 \
  --no-webui \
  > "$LOG_FILE" 2>&1 < /dev/null &
PID=$!
echo "$PID" > "$PID_FILE"

for _ in $(seq 1 120); do
  if curl -fsS --max-time 2 "$HEALTH_URL" 2>/dev/null | grep -q ok; then
    echo "llama-server ready on ${HOST}:${PORT} (pid $PID, log $LOG_FILE)"
    exit 0
  fi
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "ERROR: llama-server exited during startup; last log lines:" >&2
    tail -n 20 "$LOG_FILE" >&2 || true
    exit 1
  fi
  sleep 1
done

echo "ERROR: timed out waiting for llama-server health at $HEALTH_URL" >&2
exit 1
