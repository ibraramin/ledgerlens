#!/usr/bin/env bash
# Self-contained Alembic verification: start db only, upgrade head, assert no schema drift
# between models and migrations (`alembic check`), then stop the db.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
COMPOSE=(docker compose -f deploy/docker-compose.yml)

"${COMPOSE[@]}" up -d --wait db
cleanup() { "${COMPOSE[@]}" stop db >/dev/null 2>&1 || true; "${COMPOSE[@]}" down >/dev/null 2>&1 || true; }
trap cleanup EXIT

cd apps/api
uv run alembic upgrade head
uv run alembic check
