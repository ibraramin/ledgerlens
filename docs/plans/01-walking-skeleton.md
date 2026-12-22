# Plan 1 — Walking skeleton (thin vertical slice)

- **Owner:** orchestrator · **Status:** ready to execute · **Est:** 3–4 h
- **North-star link:** delivers the “smallest and simplest version, easily upgradable” the founder
  asked for — every layer (upload → queue → parse → extract → validate → API → UI → compose → gate)
  exists once, in its final shape, so later plans deepen modules instead of rewriting them.
- **Spec refs:** FR-1.1, FR-1.2, FR-1.7, FR-2.1 (subset), FR-3.1, FR-4.1, FR-4.5, FR-6 (minimal).

## Scope (in)
- Repo hygiene: `.gitignore`, `.python-version` (3.12), `.env.example`, `Makefile`, `README.md` stub,
  `scripts/gates/task-gate.sh`, `scripts/smoke.sh`, `scripts/gen_fixtures.py`.
- `apps/api` uv project: FastAPI app + Celery worker + SQLAlchemy 2 + Alembic migration 0001.
- Tables (subset of spec §6): `documents`, `jobs`, `document_events`, `extraction_versions`,
  `invoice_records`, `validation_findings` — columns per spec; other tables arrive in P3/P4.
- Pipeline v0 (single **digital PDF** path): SHA-256 content-addressed store + exact dedupe →
  PyMuPDF text extraction (pages) → deterministic regex extractor → validation (3 rules) →
  persist extraction version + invoice record + findings + events.
- API v0 (no auth yet — P6): `GET /health`, `GET /ready`, `POST /api/v1/documents` (multi-file PDF
  upload, magic-byte + size check, 415 for non-PDF), `GET /api/v1/documents`,
  `GET /api/v1/documents/{id}`, `GET /api/v1/documents/{id}/status`,
  `GET /api/v1/documents/{id}/file`.
- Celery task `process_document` with status/stage/progress transitions and retry/failure recording
  in `jobs`; duplicate upload returns existing doc with `duplicate_of` and no new job.
- Minimal web (`apps/web`, Vite React TS): upload PDF(s), poll list + detail, show extracted fields
  and findings. Plain CSS; real design comes in P5.
- Compose (`deploy/docker-compose.yml`): `db` (ParadeDB image, fallback pgvector image documented),
  `redis`, `api`, `worker`, `web` (nginx serving built SPA + `/api` proxy); named volumes; healthchecks.
- Tests: extractor unit, validator unit, API integration (TestClient + real test DB, Celery eager),
  corrupt-PDF failure path; committed fixture PDF from `gen_fixtures.py`.
- Fixture: 1-page digital invoice PDF with Invoice No, date, supplier, subtotal/tax/total, 2 line
  items (ReportLab generator).

## Non-goals (later plans)
OCR/images/spreadsheets/CSV (P2), LLM + evidence bboxes + full rules + corrections (P3), search +
reconcile + exports + stats (P4), full UI (P5), auth/rate-limits/hardening (P6), eval (P7), docs
polish + deploy + video (P8). No design-system work in P1.

## Work breakdown
1. **Hygiene**: root files; `scripts/gates/task-gate.sh` (runs each arg command via `bash -lc`, prints
   result, exits non-zero on first failure); `.gitignore` (`eval/data`, `.venv`, `node_modules`, `dist`,
   `.env`, `data/`, `__pycache__`, `.pytest_cache`, `blobs/`).
2. **API skeleton**: `apps/api/pyproject.toml` (deps in ADR-0001/0002; dev deps pytest/httpx/reportlab/ruff/mypy),
   `ledgerlens/{main,config,db,models,schemas,storage,events}.py`, `alembic` + `migrations/0001_init.py`.
3. **Pipeline v0**: `pipeline/text.py` (`extract_pdf_pages`), `pipeline/deterministic.py`
   (`extract_invoice_v0` returns `{data, confidence, evidence}`), `pipeline/validate.py` (rule registry
   shape: `Rule` dataclass → findings; rules `MISSING_REQUIRED_FIELD`, `TOTAL_MISMATCH`,
   `CURRENCY_MISSING`), `pipeline/tasks.py` (Celery app, `process_document`, `finalize_document`).
4. **Routes v0**: `api/routes/{documents,health}.py` per API v0 above.
5. **Fixtures & tests**: `scripts/gen_fixtures.py` → `tests/fixtures/sample_invoice.pdf`;
   `tests/conftest.py`, `tests/test_deterministic.py`, `tests/test_validate.py`, `tests/test_api_documents.py`.
   Test DB: `TEST_DATABASE_URL` (compose service `db` exposed on localhost; tests create/drop schema).
6. **Web v0**: `apps/web` Vite + React + TS; `src/api.ts`, `App.tsx` (upload + list + detail);
   `npm run build`, `tsc --noEmit`.
7. **Compose**: `deploy/docker-compose.yml`, `deploy/Dockerfile.api`, `deploy/nginx.conf`;
   `apps/web` built in a node stage or mounted build; `.env.example`.
8. **Smoke**: `scripts/smoke.sh` — `curl /health` → upload fixture → poll `/status` until
   `completed` (≤ 30 s) → assert `invoice_number`, `supplier_name`, `total` non-null and findings
   present via `jq` → exit 0.
9. **Screenshot gate**: Playwright one-off script (`scripts/screenshot.mjs` or `npx playwright`) drives
   the compose UI: upload fixture → open detail → save `/var/tmp/opencode/shots/p1-walking-skeleton.png`;
   orchestrator inspects via `@observer` and records claim→evidence.
10. **Panels + commit**: task-gate, ≥2 reviewer + ≥2 requirements lanes, state/handoff update, commit.

## DoD (runnable; last step of plan)
```bash
# 1 lint/type/tests (from apps/api; test DB available on localhost:5433)
cd apps/api && uv run ruff check . && uv run mypy ledgerlens && uv run pytest -q
# 2 full stack smoke from clean compose
docker compose -f deploy/docker-compose.yml up -d --build --wait
bash scripts/smoke.sh
docker compose -f deploy/docker-compose.yml down
# 3 web build
cd apps/web && npm ci && npm run build
# wrapped by:
bash scripts/gates/task-gate.sh \
  "cd apps/api && uv run ruff check . && uv run mypy ledgerlens && uv run pytest -q" \
  "docker compose -f deploy/docker-compose.yml up -d --build --wait && bash scripts/smoke.sh && docker compose -f deploy/docker-compose.yml down" \
  "cd apps/web && npm ci && npm run build"
```
Expected: exit code 0 for every command. Screenshot exists at the stated path and was observed.

## Acceptance criteria
- One command brings up the full stack; `smoke.sh` passes against a clean database/volume.
- Digital PDF fixture: upload → 202 → completed in < 5 s (local) with correct `invoice_number`,
  `invoice_date`, `supplier_name`, `subtotal`, `tax`, `total`, `currency` and line items; findings
  computed; events + job rows written.
- Duplicate upload → returns existing document (`duplicate_of`), no second job; non-PDF → 415;
  corrupt PDF (valid magic, garbage body) → `failed` with `error_code=UNREADABLE_PDF`, worker stays alive.
- Unknown fields remain `null` (no invented values).
- UI shows upload, list, detail with fields + findings; screenshot observed.
- All tests/lint/type checks green; review panel: ≥1 APPROVE per family, 0 blocking findings.

## Review panel focus (P1)
- R1 correctness: status machine, dedupe race, corrupt PDF failure path, idempotency of task retry.
- R2 contract/security: error envelope, upload validation (magic bytes, size), no path traversal,
  no secrets committed, schema/migration consistency.
- Q1 scope: matches this plan's in-scope list, no scope creep into P2–P5 features.
- Q2 evidence: DoD commands actually run and outputs match claims; screenshot path verified.

## Risks / notes
- ParadeDB image pull may be slow/failing → check `docker manifest inspect paradedb/paradedb` first;
  fallback `pgvector/pgvector:pg17` recorded in compose comment + ADR-0003.
- Test DB isolation: use separate schema/database (`ledgerlens_test`) created by fixture; never the
  compose app DB. Ports: db 5433→5432, redis 6380→6379, api 8000, web 5173/8088.
- Keep P1 migration identical to spec column names so P3/P4 migrations only add.
