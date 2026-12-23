#!/usr/bin/env bash
# Self-contained backend checks: start only db+redis, run lint/type/tests, then stop them.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# shellcheck source=scripts/lib/ensure_env.sh
source "$ROOT/scripts/lib/ensure_env.sh"
COMPOSE=(docker compose -f deploy/docker-compose.yml)

"${COMPOSE[@]}" up -d --wait db redis
cleanup() { "${COMPOSE[@]}" down >/dev/null 2>&1 || true; }
trap cleanup EXIT

(cd apps/api && uv run ruff check . && uv run mypy ledgerlens && uv run pytest -q)

cleanup
trap - EXIT
