#!/usr/bin/env bash
# task-gate.sh — run every Definition-of-Done command; fail non-zero on first failure.
# Usage: bash scripts/gates/task-gate.sh "<cmd>" ["<cmd>" ...]
set -uo pipefail

if [ "$#" -eq 0 ]; then
  echo "usage: $0 \"<command>\" [\"<command>\" ...]" >&2
  exit 2
fi

LOG_DIR="${GATE_LOG_DIR:-/var/tmp/opencode/gates}"
mkdir -p "$LOG_DIR"
STAMP="$(date +%Y%m%d-%H%M%S)"
LOG="$LOG_DIR/gate-$STAMP.log"
: > "$LOG"

i=0
for cmd in "$@"; do
  i=$((i + 1))
  echo "==> [$i/$#] $cmd" | tee -a "$LOG"
  # Run in this project root regardless of caller cwd.
  ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
  if (cd "$ROOT" && bash -lc "$cmd") 2>&1 | tee -a "$LOG"; then
    echo "--- PASS [$i/$#]" | tee -a "$LOG"
  else
    rc=${PIPESTATUS[0]}
    echo "--- FAIL [$i/$#] exit=$rc (log: $LOG)" | tee -a "$LOG"
    exit "$rc"
  fi
done

echo "GATE PASSED ($# command(s)) — log: $LOG"
