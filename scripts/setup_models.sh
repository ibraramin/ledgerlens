#!/usr/bin/env bash
# Idempotent local model setup for LedgerLens (nothing here is committed to git).
#
# Downloads:
#   - llama.cpp prebuilt CUDA binaries (llama-server) pinned to a release tag
#   - Qwen3-4B-Instruct-2507 Q4_K_M GGUF (sha256-verified)
#   - embeddinggemma-300m + bge-reranker-base ONNX models via fastembed (optional)
#
# Usage: scripts/setup_models.sh [--llm-only|--all] [--skip-embeddings]
# Env:   LL_MODELS_DIR (default ~/models/ledgerlens), LLAMA_TAG, LLAMA_CUDA_VARIANT
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODELS_DIR="${LL_MODELS_DIR:-$HOME/models/ledgerlens}"
LLAMA_TAG="${LLAMA_TAG:-b13604}"
# CUDA runtime variant: 13.5 (driver 620+/CUDA UMD 13.5) or 12.8 (older drivers).
LLAMA_CUDA_VARIANT="${LLAMA_CUDA_VARIANT:-13.5}"
GGUF_NAME="Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
GGUF_URL="https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/${GGUF_NAME}"
GGUF_SHA256="3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"
RELEASE_BASE="https://github.com/ggml-org/llama.cpp/releases/download/${LLAMA_TAG}"
# Pinned sha256 for the default tag/variant tarballs (verified when downloading).
CUDART_SHA256_DEFAULT="ce2ffedcf2e1bb5d0f936e198960e7f165b071ee172af8adea4522472288bed1"
LLAMA_SHA256_DEFAULT="21433fad56cbd6cc65d4e396473579cbc5c84b7595130823420ddd531b23638d"

WITH_EMBEDDINGS=1
for arg in "$@"; do
  case "$arg" in
    --llm-only) WITH_EMBEDDINGS=0 ;;
    --skip-embeddings) WITH_EMBEDDINGS=0 ;;
    --all) WITH_EMBEDDINGS=1 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

LLAMA_DIR="$MODELS_DIR/llama.cpp"
GGUF_DIR="$MODELS_DIR/gguf"
DL_DIR="$MODELS_DIR/downloads"
FASTEMBED_DIR="$MODELS_DIR/fastembed"
mkdir -p "$LLAMA_DIR" "$GGUF_DIR" "$DL_DIR"

echo "==> models dir: $MODELS_DIR"

# --- 1. llama.cpp prebuilt binaries -----------------------------------------
SERVER_BIN=""
if [ -f "$LLAMA_DIR/.server_path" ]; then
  SERVER_BIN="$(cat "$LLAMA_DIR/.server_path")"
fi
if [ -n "$SERVER_BIN" ] && [ -x "$SERVER_BIN" ]; then
  echo "==> llama.cpp: present ($SERVER_BIN)"
else
  CUDART_NAME="cudart-llama-${LLAMA_TAG}-bin-ubuntu-cuda-${LLAMA_CUDA_VARIANT}-x64.tar.gz"
  LLAMA_NAME="llama-${LLAMA_TAG}-bin-ubuntu-cuda-${LLAMA_CUDA_VARIANT}-x64.tar.gz"
  for name in "$CUDART_NAME" "$LLAMA_NAME"; do
    if [ ! -s "$DL_DIR/$name" ]; then
      echo "==> downloading $name"
      curl -fL --retry 3 --retry-delay 2 -C - -o "$DL_DIR/$name" "$RELEASE_BASE/$name"
    fi
  done
  if [ "$LLAMA_TAG" = "b13604" ] && [ "$LLAMA_CUDA_VARIANT" = "13.5" ]; then
    echo "==> verifying tarball sha256"
    for pair in "$CUDART_NAME:$CUDART_SHA256_DEFAULT" "$LLAMA_NAME:$LLAMA_SHA256_DEFAULT"; do
      name="${pair%%:*}"; expected="${pair##*:}"
      actual="$(sha256sum "$DL_DIR/$name" | awk '{print $1}')"
      if [ "$actual" != "$expected" ]; then
        echo "ERROR: sha256 mismatch for $name: expected $expected got $actual" >&2
        exit 1
      fi
    done
  fi
  echo "==> extracting llama.cpp binaries"
  tar -xzf "$DL_DIR/$CUDART_NAME" -C "$LLAMA_DIR"
  tar -xzf "$DL_DIR/$LLAMA_NAME" -C "$LLAMA_DIR"
  SERVER_BIN="$(find "$LLAMA_DIR" -type f -name llama-server -perm -u+x | head -n 1)"
  if [ -z "$SERVER_BIN" ]; then
    echo "ERROR: llama-server not found after extracting $LLAMA_NAME" >&2
    exit 1
  fi
  printf '%s' "$SERVER_BIN" > "$LLAMA_DIR/.server_path"
  echo "==> llama.cpp installed: $SERVER_BIN"
fi

# --- 2. Qwen3-4B-Instruct-2507 Q4_K_M GGUF -----------------------------------
GGUF_PATH="$GGUF_DIR/$GGUF_NAME"
if [ -f "$GGUF_PATH" ] && [ -f "$GGUF_DIR/.sha256.ok" ] \
   && [ "$(cat "$GGUF_DIR/.sha256.ok")" = "$GGUF_SHA256" ]; then
  echo "==> GGUF: present (checksum recorded)"
else
  echo "==> downloading $GGUF_NAME (2.5 GB)"
  curl -fL --retry 3 --retry-delay 2 -C - -o "$GGUF_PATH" "$GGUF_URL"
  echo "==> verifying sha256"
  ACTUAL="$(sha256sum "$GGUF_PATH" | awk '{print $1}')"
  if [ "$ACTUAL" != "$GGUF_SHA256" ]; then
    echo "ERROR: sha256 mismatch for $GGUF_NAME: expected $GGUF_SHA256 got $ACTUAL" >&2
    rm -f "$GGUF_PATH" "$GGUF_DIR/.sha256.ok"
    exit 1
  fi
  printf '%s' "$GGUF_SHA256" > "$GGUF_DIR/.sha256.ok"
  echo "==> GGUF verified"
fi

# --- 3. Embeddings + reranker (fastembed cache) ------------------------------
if [ "$WITH_EMBEDDINGS" = "1" ]; then
  echo "==> fetching embedding + reranker models"
  (cd "$ROOT/apps/api" && uv run python "$ROOT/scripts/download_models.py" \
    --cache-dir "$FASTEMBED_DIR" --components embed,rerank)
else
  echo "==> skipping embeddings/reranker (--llm-only)"
fi

SERVER_BIN="$(cat "$LLAMA_DIR/.server_path")"
python3 - "$MODELS_DIR" "$SERVER_BIN" "$GGUF_PATH" <<'PY'
import json, sys
print(json.dumps({
    "models_dir": sys.argv[1],
    "llama_server": sys.argv[2],
    "gguf": sys.argv[3],
}, indent=2))
PY
echo "MODELS OK"
