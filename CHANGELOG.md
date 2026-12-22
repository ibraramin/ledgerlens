# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer.

## [Unreleased]

### Added (2026-12-22 — P1 walking skeleton)
- **Backend** (`apps/api`, Python 3.12 / uv): FastAPI app, settings (`LL_` env prefix), SQLAlchemy 2
  models + Alembic migration `2eb8b36c02af` (tables: `documents`, `jobs`, `document_events`,
  `extraction_versions`, `invoice_records`, `validation_findings`), content-addressed blob store.
- **Pipeline v0** (digital PDF): PyMuPDF gap-aware line reconstruction + blocks with normalized
  bboxes → deterministic extractor (invoice number, date, supplier/customer, currency, subtotal,
  tax, total, line items, confidence, evidence) → validation rules (`MISSING_REQUIRED_FIELD`,
  `TOTAL_MISMATCH`, `CURRENCY_MISSING`) → Celery task with stage/progress events, job rows,
  error codes (`UNREADABLE_PDF`, `ENCRYPTED_PDF`, `NO_TEXT_FOUND`, `INTERNAL_ERROR`), idempotency.
- **API v0**: `POST/GET /api/v1/documents`, `GET /api/v1/documents/{id}`, `/status`, `/file`,
  `/health`, `/ready`; error envelope `{error:{code,message,details,request_id}}`; request-id
  middleware; 202 new / 200 duplicate / 415 unsupported+magic mismatch / 422 empty / 413 size.
- **Frontend v0** (`apps/web`, Vite + React + TS): minimal upload / document list / extraction
  detail UI with polling; `apps/web/scripts/screenshot-p1.mjs` capture script.
- **Deploy**: `deploy/docker-compose.yml` (ParadeDB Postgres 19 + pgvector + pg_search, Redis 7,
  api, Celery worker, nginx web), Dockerfiles, TCP-based DB healthcheck (fixes init-phase race),
  `.env.example`, `.dockerignore`, `Makefile`.
- **Tests**: 28 backend tests (text extraction, deterministic extractor incl. label-anchoring /
  no-invented-values, validators, API incl. duplicate, corrupt PDF, magic mismatch, empty file,
  oversized 413, multi-file atomicity, event rows, redelivery/claim-guard, unexpected-error
  terminal failure, 404/422/500 envelopes with request-id); ruff + mypy clean.
- **Review hardening (commit `d459856`)**: label-only supplier/date extraction; atomic
  `queued→processing` task claim + rollback-safe failure recording; duplicate responses carry
  `duplicate_of`; Decimal totals serialized 2-dp; generic 500 error envelope with single
  request-id source; `uv sync --locked` image build; pinned `paradedb/paradedb:0.28.3-pg19`;
  DB password via `deploy/.env` (`POSTGRES_PASSWORD` required), ports bound to 127.0.0.1;
  nginx server-level security headers + JSON 413 envelope; `scripts/clean_smoke.sh` /
  `scripts/api_checks.sh` self-contained DoD steps; `docs/evidence/p1/VERIFICATION.md`.
- **Scripts**: `scripts/gen_fixtures.py` (committed `tests/fixtures/sample_invoice.pdf`),
  `scripts/smoke.sh` (idempotent end-to-end smoke incl. duplicate + 415 checks),
  `scripts/gates/task-gate.sh`.
- **Evidence**: screenshot `/var/tmp/opencode/shots/p1-walking-skeleton.png` (observed PASS);
  gate log `/var/tmp/opencode/gates/gate-20261222-190858.log`.

### Fixed (2026-12-22)
- Spec FR-3.4 tolerance clarified to `abs_tol=0.02, rel_tol=0.001`.
- Compose DB healthcheck now targets TCP (`pg_isready -h 127.0.0.1`) so the API does not race
  Postgres' init-phase temp server on a clean volume.

### Added (2026-12-22 — P0 planning)
- Project scaffold: `docs/`, `state/`, `eval/`, `scripts/gates/task-gate.sh`.
- `docs/NORTH-STAR.md` (draft for founder confirmation), `docs/specs/001-ledgerlens.md`.
- ADR-0001 stack & architecture, ADR-0002 local AI models, ADR-0003 search/storage,
  ADR-0004 frontend & public demo, ADR-0005 evaluation datasets.
- Master roadmap `docs/plans/00-master-roadmap.md` + Plans 01–08.
- Priming state files (`state/session-state.json`, `state/handoff/`), `docs/activeContext.md`.
- Brief PDF preserved at `docs/brief/Ai Engineer Task 1.3.pdf`.
