#!/usr/bin/env bash
# Plan 5 E2E (screenshot gate): live compose stack journey + static demo snapshot journey.
#   live: clean volumes -> compose up (extraction=never, embeddings=hash, reranker=lexical)
#         -> Playwright e2e/live.spec.ts -> stack down
#   demo: build:demo -> Playwright e2e/demo.spec.ts (config starts `npm run preview:demo`)
# Screenshots land in /var/tmp/opencode/shots/p6/, logs under /var/tmp/opencode/.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

API="${API_BASE:-http://127.0.0.1:8000}"
WEB="${WEB_BASE:-http://127.0.0.1:8088}"
TMP_DIR="${GATE_TMP_DIR:-/var/tmp/opencode}/p6-e2e"
LIVE_LOG="${E2E_LIVE_LOG:-/var/tmp/opencode/p6-e2e-live.log}"
DEMO_LOG="${E2E_DEMO_LOG:-/var/tmp/opencode/p6-e2e-demo.log}"
SHOT_DIR="${PW_SHOTS_DIR:-/var/tmp/opencode/shots/p6}"
OVERRIDE="$TMP_DIR/compose.override.yml"

mkdir -p "$TMP_DIR" "$SHOT_DIR" "$(dirname "$LIVE_LOG")" "$(dirname "$DEMO_LOG")"
# Start from a clean set of our screenshot names so the final count reflects this run.
# Other files in SHOT_DIR (e.g. orchestrator debug captures) are left untouched.
SHOT_NAMES=(
  01-login 02-dashboard 03-upload 04-documents 05-detail-extraction 06-detail-history
  07-detail-raw-text 08-detail-findings 08b-finding-dialog 09-review-queue 10-search
  11-reconcile 12-jobs 13-settings-dark 14-dashboard-dark 15-mobile 16-not-found
  demo-01-dashboard demo-02-detail demo-03-review demo-04-search demo-05-reconcile
  demo-06-jobs demo-07-upload
)
for name in "${SHOT_NAMES[@]}"; do
  rm -f "$SHOT_DIR/$name.png"
done

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
export E2E_ADMIN_EMAIL="$LL_ADMIN_EMAIL" E2E_ADMIN_PASSWORD="$LL_ADMIN_PASSWORD"

cat > "$OVERRIDE" <<'YAML'
services:
  api:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
      # Fresh dashboard KPIs after uploads/reconcile within the same test run.
      LL_STATS_CACHE_TTL_S: "0"
      # E2E drives many rapid UI requests with one JWT; rate limits are covered by
      # tests/test_security_observability.py and scripts/auth_smoke.sh.
      LL_RATE_LIMIT_ENABLED: "false"
  worker:
    environment:
      LL_EXTRACTION_MODE: never
      LL_EMBEDDINGS_PROVIDER: hash
      LL_RERANKER_PROVIDER: lexical
YAML

COMPOSE_BASE=(docker compose -f "$ROOT/deploy/docker-compose.yml")
COMPOSE=(docker compose -f "$ROOT/deploy/docker-compose.yml" -f "$OVERRIDE")
cleanup() {
  "${COMPOSE[@]}" down --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== Plan 5 E2E: live stack (extraction=never, embeddings=hash, reranker=lexical)"
"${COMPOSE_BASE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
"${COMPOSE[@]}" up -d --build --wait

for _ in $(seq 1 90); do
  if curl -fsS "$API/ready" | grep -q '"status":"ready"' &&
    curl -fsS "$WEB/health" | grep -q '"status":"ok"'; then
    break
  fi
  sleep 1
done
curl -fsS "$API/ready" | grep -q '"status":"ready"' || {
  echo "API not ready: $(curl -fsS "$API/ready" || true)" >&2
  exit 1
}
curl -fsS "$WEB/health" >/dev/null
echo "== live stack ready: $(curl -fsS "$API/health")"

(cd apps/web && PW_MODE=live npx playwright test e2e/live.spec.ts) 2>&1 | tee "$LIVE_LOG"
echo "== live Playwright passed: $LIVE_LOG"

# Tear the live stack down before the static demo phase (leaves no running containers).
"${COMPOSE[@]}" down --remove-orphans >/dev/null 2>&1 || true

echo "== demo phase: build static snapshot app"
if ! (cd apps/web && npm run build:demo) > "$TMP_DIR/demo-build.log" 2>&1; then
  tail -n 40 "$TMP_DIR/demo-build.log" >&2
  exit 1
fi

(cd apps/web && PW_MODE=demo npx playwright test e2e/demo.spec.ts) 2>&1 | tee "$DEMO_LOG"
echo "== demo Playwright passed: $DEMO_LOG"

echo "== screenshots captured: $(find "$SHOT_DIR" -maxdepth 1 -type f -name '*.png' | wc -l | tr -d ' ')"
ls -1 "$SHOT_DIR"/*.png 2>/dev/null | sed 's|.*/||' || true
echo "E2E OK"
