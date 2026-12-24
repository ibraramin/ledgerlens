#!/usr/bin/env bash
# Plan 8 delivery checks — see scripts/delivery_check.py for details.
#   bash scripts/delivery_check.sh --local [--require-clean]
#   bash scripts/delivery_check.sh --live
# WALKTHROUGH_VIDEO=/path/to/walkthrough.mp4 additionally verifies the encoded video.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 "$ROOT/scripts/delivery_check.py" "$@"
