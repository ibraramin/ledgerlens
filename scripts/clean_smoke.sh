#!/usr/bin/env bash
# Clean-state DoD: wipe volumes, build + start the whole stack, run the smoke test against
# a brand-new database, then tear down. Evidence for "compose up + smoke on clean DB".
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

[ -f deploy/.env ] || cp deploy/.env.example deploy/.env

COMPOSE=(docker compose -f deploy/docker-compose.yml)

"${COMPOSE[@]}" down -v >/dev/null 2>&1 || true
cleanup() { "${COMPOSE[@]}" down >/dev/null 2>&1 || true; }
trap cleanup EXIT

"${COMPOSE[@]}" up -d --build --wait
EXPECT_FRESH=1 bash scripts/smoke.sh

cleanup
trap - EXIT
echo "CLEAN-SMOKE OK"
