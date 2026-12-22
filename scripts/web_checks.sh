#!/usr/bin/env bash
# Plan 5 web Definition-of-Done checks: typecheck, unit tests, live + demo builds,
# and a bundle-size report (gzip) written to /var/tmp/opencode/p5-bundle.txt.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/apps/web"

echo "==> typecheck"
npm run typecheck

echo "==> unit tests"
npm run test -- --run

echo "==> build (live)"
npm run build

echo "==> build (demo snapshot)"
npm run build:demo

REPORT="${BUNDLE_REPORT:-/var/tmp/opencode/p5-bundle.txt}"
mkdir -p "$(dirname "$REPORT")"
{
  echo "LedgerLens web bundle report — $(date -Iseconds)"
  echo
  echo "== live dist (dist/assets) =="
  find dist/assets -type f -printf '%s\t%p\n' 2>/dev/null | sort -nr | awk -F'\t' '{printf "%9d  %s\n", $1, $2}'
  echo
  echo "== live gzip =="
  total=0
  while IFS= read -r f; do
    gz=$(gzip -c "$f" | wc -c | tr -d ' ')
    raw=$(stat -c %s "$f")
    total=$((total + gz))
    printf "%9d  gz  %9d  raw  %s\n" "$gz" "$raw" "$f"
  done < <(find dist/assets -type f \( -name '*.js' -o -name '*.css' -o -name '*.html' \) | sort)
  echo
  echo "live gzip total: ${total} bytes"
  if [ -d dist-demo ]; then
    echo
    echo "== demo dist (dist-demo) =="
    du -sh dist-demo dist-demo/assets dist-demo/demo 2>/dev/null || true
    find dist-demo/assets -type f -printf '%s\t%p\n' 2>/dev/null | sort -nr | head -15
  fi
} > "$REPORT"
echo "bundle report: $REPORT"
cat "$REPORT"

echo "==> WEB CHECKS OK"
