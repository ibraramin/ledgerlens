.PHONY: up down logs api-test api-lint web-build fixtures smoke clean-smoke smoke-formats smoke-extract smoke-search datasets bench gate models llm-start llm-stop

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

smoke-formats:
	bash scripts/smoke_formats.sh

datasets:
	cd apps/api && uv run python ../../eval/datasets/build.py --subset all --inspect

smoke-extract:
	bash scripts/smoke_extract.sh

smoke-search:
	bash scripts/smoke_search.sh

models:
	bash scripts/setup_models.sh --all

llm-start:
	bash scripts/start_llm.sh

llm-stop:
	bash scripts/start_llm.sh --stop

bench:
	cd apps/api && uv run python ../../scripts/bench_ingest.py

gate:
	bash scripts/gates/task-gate.sh \
		"bash scripts/api_checks.sh" \
		"bash scripts/smoke_formats.sh" \
		"bash scripts/smoke_extract.sh" \
		"bash scripts/smoke_search.sh" \
		"bash scripts/alembic_check.sh"
