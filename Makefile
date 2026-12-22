.PHONY: up down logs api-test api-lint web-build fixtures smoke clean-smoke gate

ensure-env:
	@[ -f deploy/.env ] || cp deploy/.env.example deploy/.env

up: ensure-env
	docker compose -f deploy/docker-compose.yml up -d --build --wait

down:
	docker compose -f deploy/docker-compose.yml down

logs:
	docker compose -f deploy/docker-compose.yml logs -f --tail=100

fixtures:
	cd apps/api && uv run python ../../scripts/gen_fixtures.py

api-lint:
	cd apps/api && uv run ruff check . && uv run mypy ledgerlens

api-test:
	cd apps/api && uv run pytest -q

web-build:
	cd apps/web && npm ci && npm run build

smoke:
	bash scripts/smoke.sh

clean-smoke:
	bash scripts/clean_smoke.sh

gate:
	bash scripts/gates/task-gate.sh \
		"bash scripts/clean_smoke.sh" \
		"bash scripts/api_checks.sh" \
		"cd apps/web && npm ci && npm run build"
