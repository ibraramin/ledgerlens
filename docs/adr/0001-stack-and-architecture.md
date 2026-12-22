# ADR-0001 — Stack & architecture

**Status:** accepted (2026-12-22) · **Owner:** orchestrator

## Context
5-day portfolio build; solo dev; offline/no API keys; target 1,000-page batches; needs
background jobs, hybrid search, a solid React UI, strong security, and a story a reviewer
can follow in one sitting. Hardware: RTX 3050 4 GB, 16 cores, 14 GB RAM.

## Decision
- **Monorepo** at `apps/api` (Python 3.12 via uv) + `apps/web` (Vite React TS) + `deploy/` + `eval/`.
- **API:** FastAPI + Pydantic v2, sync SQLAlchemy 2 + psycopg3 (endpoints in threadpool; SSE async),
  OpenAPI-generated docs.
- **Queue:** Celery + Redis (`doc` queue + `llm` queue, concurrency 1 for GPU serialization),
  `acks_late`, max 3 retries, per-doc soft time limits, Redis pub/sub for SSE events.
- **Database:** single PostgreSQL 16/17 image from ParadeDB (pg_search BM25 + pgvector) with
  content-addressed local blob storage on a Docker volume; app-side `storage.py` abstraction.
- **Web:** Vite + React + TypeScript + Tailwind + TanStack Query + React Router; PDF.js; Vitest + Playwright.
- **Compose:** `db`, `redis`, `api`, `worker`, `web` (nginx + /api proxy); optional `llm` profile.
- **Migrations:** Alembic from day one.

## Alternatives considered
- **NestJS + BullMQ + Python OCR sidecar** (the brief's suggested shape): more moving parts, two
  languages for one dev in 5 days, weaker ML ecosystem fit. Rejected.
- **ARQ/Dramatiq instead of Celery:** lighter, but Celery is the most recognized/portable signal
  and has mature retry/visibility semantics. Accepted cost: a bit of boilerplate.
- **SQLite + sqlite-vec:** zero-dep but weak on concurrent workers/scale story. Rejected.
- **MinIO for blobs:** adds a service without grading value; local content-addressed store with a
  clean interface is enough.

## Consequences / risks
- **Resolved at P1 (2026-12-22):** `paradedb/paradedb:latest` currently resolves to **Postgres 19**
  with pg_search 0.28.3 + pgvector 0.8.7; compose pins `paradedb/paradedb:0.28.3-pg19`. PG 18+ images
  require mounting the volume at `/var/lib/postgresql` (not `/var/lib/postgresql/data`).
- Fallback if the ParadeDB image is unavailable: `pgvector/pgvector:pg17` + tsvector FTS (the
  SearchAdapter is abstracted for this).
- Compose DB credentials come from `deploy/.env` (`POSTGRES_PASSWORD` required; `.env.example`
  holds local-only defaults). Host ports bind to 127.0.0.1.
- Sync SQLAlchemy under async FastAPI: reads use threadpool; fine for 120 req/min targets; SSE stays async.
- Revisit if celery+redis proves flaky under stress (fallback Dramatiq).
