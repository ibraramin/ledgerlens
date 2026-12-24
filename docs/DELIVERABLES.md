# Deliverables & Submission Checklist — LedgerLens

Owner: orchestrator · Audience: reviewer matching the submission against the brief
(`docs/brief/Ai Engineer Task 1.3.pdf`) · Status: verified at the P8 delivery gate (2026-12-24).

This file maps every brief deliverable and task to a concrete artifact in the repository and to a
runnable check or recorded evidence. It contains no unchecked items; anything that was not
implemented is listed under [Known gaps and honest limits](#known-gaps-and-honest-limits).

## Brief deliverables (1–9)

| # | Deliverable | Artifact(s) | Evidence / check | Status |
|---|---|---|---|---|
| 1 | Git repository containing the source code | https://github.com/ibraramin/ledgerlens — `main`, tag `v1.0.0`; full history with per-task commits; spec/plans/ADRs/evidence under `docs/` | `gh repo view ibraramin/ledgerlens --json visibility` → `PUBLIC`; `git ls-remote --tags origin v1.0.0`; `scripts/delivery_check.sh --live` | Verified |
| 2 | README and setup instructions | [`README.md`](../README.md) (pitch, quickstart, metrics, limitations, license); [`deploy/.env.example`](../deploy/.env.example); [`docs/TESTING.md`](TESTING.md) | Quickstart steps verified against `Makefile`, `deploy/docker-compose.yml`, `scripts/lib/ensure_env.sh`; README links checked by `scripts/delivery_check.sh --local` | Verified |
| 3 | Architecture diagram and database schema | [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) + [`docs/assets/architecture.png`](assets/architecture.png) (source `.dot`); [`docs/SCHEMA.md`](SCHEMA.md) + [`docs/assets/schema.png`](assets/schema.png) (ER diagram, data dictionary, index rationale, migration history) | Diagrams render from committed Graphviz sources; R1 review checks them against `models.py`, migrations and compose topology; `scripts/delivery_check.sh --local` checks the files/SVG roots | Verified |
| 4 | Working backend API and frontend | `apps/api` (FastAPI, Celery, Alembic; [`docs/openapi.json`](openapi.json)); `apps/web` (Vite/React/TypeScript SPA); [`deploy/docker-compose.yml`](../deploy/docker-compose.yml) | Live stack E2E `scripts/e2e.sh` (Playwright journey against compose: login, upload, OCR, correction, review, search, reconcile, jobs, tokens); deployed static demo E2E + screenshots in `docs/evidence/p8/`; CI workflow `.github/workflows/ci.yml` | Verified |
| 5 | PDF, image, Excel and CSV processing pipelines | `apps/api/ledgerlens/pipeline/` (`ingest`, `pdf`, `images`, `tabular`, `classify`, `deterministic`, `fuse`, `validate`, `indexing`, `search`, `reconcile`) + `ai/ocr.py`; [`docs/PIPELINES.md`](PIPELINES.md) | `apps/api/tests` (315 tests) incl. format matrix/hostile fixtures; `scripts/eval.sh --suite smoke`; full P7 evaluation report and preprocess ablation in [`docs/EVALUATION.md`](EVALUATION.md) | Verified |
| 6 | Automated tests and test results | `apps/api/tests` (315 pytest), `apps/web` Vitest + Playwright `apps/web/e2e/`; [`docs/TESTING.md`](TESTING.md); CI workflow; `docs/evidence/p7/VERIFICATION.md` | P8 final gate `task-gate.sh` PASS (log path in `state/handoff/latest.md`); CI latest run green on `main`; `scripts/e2e.sh` live+demo journeys pass | Verified |
| 7 | Evaluation report with actual measured metrics | [`docs/EVALUATION.md`](EVALUATION.md) (rendered from `eval/reports/eval-latest.json`, report commit `004dc20`) and [`docs/BENCHMARKS.md`](BENCHMARKS.md) (from `eval/reports/perf-20261224-051746.json`); charts in `docs/assets/eval/` | Drift checks: `uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md`; `python3 scripts/render_benchmarks.py --report eval/reports/perf-20261224-051746.json --doc docs/BENCHMARKS.md --check`; **555 completed + 5 expected hostile rejections, 0 unexpected**; hybrid **180/0 failures** | Verified |
| 8 | Recorded walkthrough of the working application | Video: [walkthrough.mp4](https://github.com/ibraramin/ledgerlens/releases/download/v1.0.0/walkthrough.mp4) (GitHub Release `v1.0.0`); poster `docs/assets/walkthrough-poster.jpg`; script/chapter guide [`docs/WALKTHROUGH.md`](WALKTHROUGH.md) | Recorded from the real local compose stack via `scripts/walkthrough.sh` (Playwright 1440×900 video + espeak-ng narration + ffmpeg H.264/AAC); `ffprobe` stream/duration checks; release asset HTTP 200 in `scripts/delivery_check.sh --live`; sampled frames observer-reviewed in `docs/evidence/p8/SCREENSHOT-REVIEW.md` | Verified |
| 9 | AI prompts and disclosure of AI-assisted development | [`docs/PROMPTS.md`](PROMPTS.md) (verbatim production prompt + composition/defenses/versioning); [`docs/AI_DISCLOSURE.md`](AI_DISCLOSURE.md) (development AI assistance, runtime models, human verification, limits, licenses); source prompts in `apps/api/ledgerlens/ai/prompts/` | Prompt text matches source files verbatim; runtime prompt inventory grep documented in `PROMPTS.md`; disclosure claims cite repo artifacts/tests | Verified |

## Brief tasks (1–7)

| Task | Covered by | Primary evidence | Status |
|---|---|---|---|
| Task 1 — Document Processing (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV; multi-page/sheet; poor quality; corrupt) | `pipeline/ingest.py`, `pdf.py`, `images.py`, `tabular.py`, `ai/ocr.py`, `formats.py`; [`docs/PIPELINES.md`](PIPELINES.md) | Format matrix + hostile fixtures in `apps/api/tests`; 315 tests; full deterministic corpus (375 public + 185 synthetic): 555 completed, 5 expected hostile rejections with structured error codes (`EMPTY_FILE`, `MAGIC_MISMATCH`, `UNREADABLE_PDF`, `CORRUPT_FILE`, `NO_TEXT_FOUND`), 0 unexpected | Verified |
| Task 2 — AI Information Extraction (canonical fields + line items, structured JSON, no invention) | `pipeline/deterministic.py`, `pipeline/fuse.py`, `ai/llm.py`, `ai/prompting.py`, `ai/schema.py`; [`docs/PROMPTS.md`](PROMPTS.md) | Synthetic suite 0.999 exact / 99.4% table exact (deterministic) and 0.998 / 96.7% (hybrid); explicit-null hallucination 0/52 deterministic and 0/17 hybrid; evidence-gated fusion tests (`test_fuse`, `test_llm`, `test_prompting`) | Verified |
| Task 3 — Data Validation (missing fields, bad numbers, duplicates, inconsistencies; manual review) | `pipeline/validate.py` (18 rules), `pipeline/findings.py`, `pipeline/validation_service.py`; [`docs/PIPELINES.md`](PIPELINES.md) | Seeded-anomaly detection 64/64 (deterministic) and 27/27 (hybrid); clean-corpus FPR 1/72 and 2/23; duplicates/near-duplicates tests; review queue + approval block (409) in Playwright E2E | Verified |
| Task 4 — Backend API (uploads, processing status, results, search, corrections, failed-job reprocessing, background processing) | `apps/api/ledgerlens/api/routes/*.py`, `pipeline/tasks.py`, `celery_app.py`; [`docs/openapi.json`](openapi.json) | OpenAPI contract/freshness test; 315 backend tests; Celery eager + live compose E2E; auth smoke (`scripts/auth_smoke.sh`); job retry/reprocess E2E | Verified |
| Task 5 — Database and Search (metadata, extracted text, results, validation errors, history; keyword + semantic search) | `apps/api/ledgerlens/models.py`, `apps/api/migrations/versions/`, `pipeline/indexing.py`, `pipeline/search.py`; [`docs/SCHEMA.md`](SCHEMA.md) | `scripts/alembic_check.sh` clean; search eval (36 queries): keyword MRR 0.9350 / nDCG 0.9189, semantic 0.7806 / 0.7086, hybrid 0.8840 / 0.7989, hybrid+rerank 0.9167 / 0.8774; search API tests + E2E | Verified |
| Task 6 — Frontend (multi-upload, progress, inspect, review errors, correct values, search) | `apps/web/src/**` (React SPA); static Pages demo (`VITE_DEMO=true`); [`docs/WALKTHROUGH.md`](WALKTHROUGH.md) | Vitest suite; Playwright live E2E (login/upload/detail/correction/review/search/reconcile/jobs/tokens); deployed Pages demo E2E; screenshots in `docs/assets/screenshots/` and live URL https://ibraramin.github.io/ledgerlens/ | Verified |
| Task 7 — Testing and Evaluation (automated tests across processing/OCR/spreadsheets/extraction/validation/API/failures; labeled data; accuracy, time, success/failure rate) | `apps/api/tests`, `apps/web/src/**/*.test.tsx`, `apps/web/e2e`, `eval/`, `scripts/eval.sh`, `scripts/bench.sh`; [`docs/EVALUATION.md`](EVALUATION.md), [`docs/BENCHMARKS.md`](BENCHMARKS.md), [`docs/TESTING.md`](TESTING.md) | P7 evaluation report with measured accuracy, validation detection/FPR, hallucination, injection, reconciliation, search MRR/nDCG; benchmarks (1,000-page median 3.12 s; OCR warm 2.137 p/s; 200-doc batch 200/200 in 15.62 s; peak RSS 634.5 MB); suite green in local gate and CI | Verified |

## Cross-cutting brief asks (performance, speed, scalability, reliability, security)

| Ask | What was built | Measured / verified evidence |
|---|---|---|
| Speed | Digital PDF text layer, batched embeddings, process-pool OCR with preprocessing, asynchronous workers | 1,000-page digital PDF end-to-end median **3.12 s**; OCR warm **2.137 pages/s**; upload ack p95 **15.84 ms**; API list p95 **44.88 ms** (`docs/BENCHMARKS.md`) |
| Scalability | Stateless API replicas, Celery worker pool, dedicated single-concurrency `llm` queue, keyset pagination, bounded candidate caps, HNSW/BM25 indexes | Architecture/scaling notes in [`docs/ARCHITECTURE.md`](ARCHITECTURE.md); 200-doc mixed batch **200/200 in 15.62 s**; single-slot LLM serialization documented in [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) |
| Reliability | Celery acks_late + retries/backoff + soft/hard limits, stale-claim reaper, orphan blob GC under advisory lock, structured error codes, deterministic-tier fallback for every LLM failure | Hostile corpus: 5 expected structured failures / 0 crashes; reliability tests in `apps/api/tests/test_security_reliability.py`; pipeline recovery docs in [`docs/PIPELINES.md`](PIPELINES.md) |
| Security | Auth-by-default (argon2id, 15-min JWT + rotating single-use refresh, scoped API tokens), rate limits, upload validation/caps, CSP/security headers, injection fencing + evidence gate, redacted logs, Prometheus gating | [`docs/SECURITY.md`](SECURITY.md); `test_security_{auth,hardening,observability,reliability}.py`; `scripts/auth_smoke.sh`; injection eval **0 leaks / 5 docs**; `docs/evidence/p6/VERIFICATION.md` |

## Brief technology suggestions → choices made

| Suggested | Chosen | Why (decision record) |
|---|---|---|
| React / Next.js | React 18 + Vite 6 + TypeScript strict, Tailwind v4, TanStack Query, React Router (no SSR/Next) | Single-user local SPA; no SEO/SSR need; static `VITE_DEMO` build for Pages ([ADR-0004](adr/0004-frontend-demo.md)) |
| Node.js / NestJS backend | Python 3.12 + FastAPI + SQLAlchemy + Alembic + uv | Same language as OCR/document/ML tooling; typed Pydantic v2 + mypy ([ADR-0001](adr/0001-stack-and-architecture.md)) |
| Python OCR tools | RapidOCR with bundled PP-OCRv6 small ONNX models on onnxruntime CPU, plus PyMuPDF for digital PDFs | Offline, no runtime model download, no system OCR binaries ([ADR-0002](adr/0002-local-ai-models.md)) |
| pandas / openpyxl | openpyxl + `xlrd`/`xlwt`-compatible handling, stdlib `csv`, custom bounded readers | Row/column/merged-cell caps and formula neutralization under our control (see [PIPELINES.md](PIPELINES.md#5-spreadsheets--csv-pipeline-tabularpy)) |
| LLM API | Local llama.cpp `llama-server` + Qwen3-4B-Instruct-2507 Q4_K_M; deterministic extractor always runs; cloud adapter slot only | No API keys, offline-capable; evidence-gated fusion ([ADR-0002](adr/0002-local-ai-models.md)) |
| PostgreSQL / MongoDB | PostgreSQL 19 (ParadeDB 0.28.3 image) | Relational audit/version data + `pg_search` BM25 + `pgvector` HNSW + `pg_trgm` in one store ([ADR-0003](adr/0003-search-storage.md)) |
| Redis / BullMQ | Redis 7 + Celery (prefork workers, dedicated single-slot `llm` queue, beat reaper) | Mature Python task queue with acks_late/retries; Redis also caches, rate-limits, pub/sub for SSE ([ADR-0001](adr/0001-stack-and-architecture.md)) |
| Vector database | `pgvector` HNSW inside PostgreSQL | Transactional consistency with document records, fewer services; benchmarked latency in [BENCHMARKS.md](BENCHMARKS.md) ([ADR-0003](adr/0003-search-storage.md)) |

## Verification commands (P8)

Run from the repository root:

```bash
# Local gate (backend, web, E2E, docs/links/hygiene, eval + benchmark drift guards)
bash scripts/gates/task-gate.sh \
  "bash scripts/api_checks.sh" \
  "bash scripts/web_checks.sh" \
  "bash scripts/e2e.sh" \
  "bash scripts/delivery_check.sh --local" \
  "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md" \
  "python3 scripts/render_benchmarks.py --report eval/reports/perf-20261224-051746.json --doc docs/BENCHMARKS.md --check"

# Live checks (public repo, Pages demo, CI + Pages runs, release asset, remote tag)
bash scripts/delivery_check.sh --live

# Walkthrough video (encoded artifact + nested video checks)
WALKTHROUGH_VIDEO=/var/tmp/opencode/p8-walkthrough/walkthrough.mp4 bash scripts/delivery_check.sh --local
```

Recorded results of these commands, CI run URLs and screenshots are in
[`docs/evidence/p8/VERIFICATION.md`](evidence/p8/VERIFICATION.md) and
[`docs/evidence/p8/SCREENSHOT-REVIEW.md`](evidence/p8/SCREENSHOT-REVIEW.md); the final gate log path
is in `state/handoff/latest.md`.

## Known gaps and honest limits

Nothing below is hidden from a reviewer; details and numbers are in
[`docs/EVALUATION.md`](EVALUATION.md), [`docs/SECURITY.md`](SECURITY.md) and
`state/session-state.json`.

- **Public dataset accuracy is low** (CORD-v2, SROIE, InvoiceOCR-Synth, Amazon ConfBench) because
  annotation schemas and layouts differ from the canonical invoice rules; the synthetic suite is
  stronger (0.999 / 0.998 exact) but template-generated. Both are reported as measured.
- **Hybrid evaluation is a pre-registered 180-doc sample** (full deterministic pass: 555 completed
  + 5 expected hostile rejections); only record 0 of multi-record documents is scored.
- **Hybrid clean-document FPR is 2/23** (OCR noise); deterministic is 1/72.
- **Prompt-injection redaction is heuristic** (line-based); evaluation shows 0/5 leaks but it is not
  a formal guarantee.
- **Search rerank is off by default**: +0.08 nDCG@10 at ~1.39 s p95 on CPU.
- **Single workspace**: all authenticated users see all documents; no multi-tenant isolation.
  The static Pages demo is a snapshot with an in-browser API shim, not the backend; XLSX export
  and full validation are live-only.
- **`DUPLICATE_FILE` is effectively dormant** in the current pipeline (upload dedupe returns the
  existing document instead of persisting a duplicate file record); near-duplicate and duplicate
  invoice rules are active. The `extract_page_tables` helper is a tested hook not called by the
  production pipeline (line-item extraction uses `line_items`). See [`docs/PIPELINES.md`](PIPELINES.md).
- **Not certified**: no SOC 2/ISO-style certification, no TLS termination in the local compose
  profile, no accounting guarantee; extracted values are review aids.
