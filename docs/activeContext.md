# Active Context (rolling memory)

## Current task
**P1 walking skeleton implemented (commit `9504e7d`) — parallel review panel running; then update handoff + close burst.**

## Project
- Repo: `/home/shafin/projects/ledgerlens` (main) · Brief: `docs/brief/Ai Engineer Task 1.3.pdf`
- Deadline: **2026-12-27** · North star: `docs/NORTH-STAR.md` · Spec: `docs/specs/001-ledgerlens.md`
- Master roadmap: `docs/plans/00-master-roadmap.md` · Current plan: `docs/plans/01-walking-skeleton.md`

## Recent decisions (latest first)
- 2026-12-22 (P1): DB image = `paradedb/paradedb:latest` → Postgres **19** with pg_search 0.28.3 +
  pgvector 0.8.7; volume must mount `/var/lib/postgresql` (not `/data`); healthcheck uses TCP
  `pg_isready -h 127.0.0.1` to avoid init-phase temp-server race.
- 2026-12-22 (P1): validation tolerances finalised: `abs_tol=0.02`, `rel_tol=0.001`.
- 2026-12-22 (P1): sync SQLAlchemy + sync FastAPI routes; Celery eager mode (`LL_CELERY_EAGER=true`)
  for API tests; tests create/drop schema via `Base.metadata` against `ledgerlens_test` DB on :5433.
- 2026-12-22 (P1): extracted text lines are reconstructed from PyMuPDF words by y-grouping with
  gap-aware spacing (so column tables are regex-parseable); evidence bboxes come from blocks.
- 2026-12-22 (P1): smoke script is idempotent (reuses duplicate doc id when already ingested).
- 2026-12-22 (P0): Stack, local AI stack, search/storage, frontend+demo, datasets → ADR-0001..0005.

## In progress
- Review panel on P1 (R1 correctness, R2 contract/security, Q1 scope, Q2 evidence) — reconcile findings.

## Next (in order)
1. Close P1: fix any blocking findings (rerun affected lane + fresh confirmation), finalize handoff, commit.
2. P2 ingestion/parsing (`docs/plans/02-ingestion-parsing.md`): OCR (RapidOCR), images/TIFF,
   XLSX/XLS/CSV, corrupt/hostile corpus, page-parallelism, **dataset download kickoff**.
3. P3 extraction tiers + LLM (llama.cpp + Qwen3-4B) + full validation + corrections.
4. P4 schema full + hybrid search + reconcile + exports + stats + SSE.
5. P5 frontend full product + demo snapshot; P6 security/perf; P7 eval/benchmarks; P8 delivery.

## Blockers / holds
- None blocking P1. Pending founder confirmations from P0: north-star draft, public repo name
  `ibraramin/ledgerlens`, walkthrough recording method, optional hosted backend (revisit at P8).
- Compose stack was left DOWN after the clean-state gate run.
