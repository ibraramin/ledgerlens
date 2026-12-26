# LedgerLens — local-first document intelligence for invoices and ledger data

[![CI](https://github.com/ibraramin/ledgerlens/actions/workflows/ci.yml/badge.svg)](https://github.com/ibraramin/ledgerlens/actions/workflows/ci.yml)
[![Pages demo](https://github.com/ibraramin/ledgerlens/actions/workflows/pages.yml/badge.svg)](https://github.com/ibraramin/ledgerlens/actions/workflows/pages.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

LedgerLens turns messy business documents — digital and scanned PDFs, JPG/PNG/TIFF images,
XLSX/XLS spreadsheets and CSV files — into validated, searchable, auditable ledger data. It runs
locally with no cloud API keys: deterministic extraction always runs, and a local
Qwen3-4B-Instruct-2507 model (llama.cpp) is fused field-by-field behind a strict evidence gate.
Everything is exposed through a FastAPI REST API with JWT/API-token auth and a React SPA, backed by
PostgreSQL (ParadeDB BM25 + pgvector), Redis and Celery. Accuracy, hallucination, validation,
reconciliation, search and performance are measured from committed artifacts, not asserted.

- **Repo:** https://github.com/ibraramin/ledgerlens
- **Live demo (static snapshot, in-browser):** https://ibraramin.github.io/ledgerlens/
- **Walkthrough video (MP4):** https://github.com/ibraramin/ledgerlens/releases/download/v1.0.0/walkthrough.mp4

[![LedgerLens walkthrough video](docs/assets/walkthrough-poster.jpg)](https://github.com/ibraramin/ledgerlens/blob/main/docs/assets/walkthrough.mp4)

> The GitHub Pages demo is a **static snapshot** built with `VITE_DEMO=true`: a precomputed dataset
> plus a browser-side API shim (MiniSearch + presets + mini re-validator). It never calls the backend;
> run `make up` for the live stack.

## What it does

- **Ingestion & parsing** — PDF (digital text layer + OCR for scanned pages), JPG/JPEG, PNG,
  multi-page TIFF, XLSX/XLS and CSV. RapidOCR (PP-OCRv6 small ONNX, CPU) with preprocessing
  (upscale, deskew, conditional denoise) and per-page caching. **v1.1:** OCR engines are selectable
  via env — `LL_OCR_ENGINE=rapidocr` (default) | `glm_ocr` | `paddleocr_vl` — with a per-page
  fallback chain (`LL_OCR_ENGINE_FALLBACK`, default `rapidocr`; remote engines need an
  operator-configured OpenAI-compatible/Ollama vision endpoint and are opt-in). Flat "one row per
  invoice" spreadsheets become multiple records per doc. SHA-256 dedupe plus perceptual/fuzzy
  near-duplicate flags. Hostile/corrupt files end as structured `failed` documents with error codes,
  never crashes.
- **Tiered extraction with evidence** — deterministic v1 extractor (label-anchored, layout/table
  heuristics, spreadsheets) always runs. In `auto` mode local Qwen3-4B-Instruct-2507 Q4_K_M via
  llama.cpp is called only when OCR share is high, core coverage is low, or line items are
  missing/inconsistent. Fusion is field-level and evidence-gated: an LLM value is accepted only if
  its cited line resolves to a real page bbox and the text supports the typed value; the LLM never
  erases a deterministic value. With no LLM running, deterministic extraction still completes every
  document (with a fallback warning). **v1.1:** the provider is a generic OpenAI-compatible client —
  any endpoint/model can be selected via env (`LL_LLM_BASE_URL`/`MODEL`/`API_KEY`,
  `LL_LLM_API_STYLE=chat_completions` or `responses`, optional extra headers/session id); local
  Qwen via llama.cpp remains the default and no vendor is hardwired.
- **Validation & review** — all 18 spec rules in one registry (required fields, date/currency/format
  checks, line-item math, subtotal/total/tax-rate checks, cross-document duplicates, low confidence,
  low OCR quality, unreadable pages, no-extraction, reconciliation-driven `CROSS_DOC_MISMATCH`) with
  configurable tolerances; `needs_review` ⇔ an open blocking finding. Manual edits create a new
  `extraction_versions` row (origin `manual`), re-validate and audit; resolve/ignore findings with a
  note; approve requires zero open blocking findings; reprocess creates a job + versions; history
  returns versions, events and findings.
- **Hybrid search** — keyword leg (ParadeDB BM25 over chunks + canonical document fields, so
  corrected values are findable), semantic leg (pgvector HNSW over 768-d `embeddinggemma-300m`
  chunks, hash fallback if models are absent), Reciprocal Rank Fusion (k=60) and optional top-25
  `bge-reranker-base` rerank. Filters (doc type, status, supplier, currency, date/total/created
  ranges, batch, rule, has-findings), keyset cursors, snippets, matched page and score breakdown.
- **Reconciliation & exports** — compare document pairs (PDF↔PDF, PDF↔XLSX/CSV partners) field by
  field with tolerance/fuzzy matching and greedy line-item comparison → `matched` / `partial` /
  `mismatched`; auto-match spreadsheet records to invoices; mismatches feed `CROSS_DOC_MISMATCH`
  findings. Exports to nested JSON, streaming CSV and XLSX with formula-leading strings neutralized.
- **Auth, tokens, limits & ops** — argon2id passwords, HS256 JWT access (15 min) + single-use
  rotating refresh (7 d), API tokens `ll_<prefix>_<secret>` (SHA-256 at rest, shown once, read/write
  scopes enforced, barred from token management), Redis sliding-window rate limits, admin-only stats.
  Structlog JSON logs with token redaction + request IDs, Prometheus `/metrics`, `document_events`
  audit trail, SSE progress, Celery retries/timeouts, stale-claim recovery, orphan-blob GC, dedicated
  single-concurrency `llm` queue.
- **Static demo build** — `VITE_DEMO=true` produces the GitHub Pages snapshot: committed precomputed
  dataset (`apps/web/public/demo/`, 10 demo documents) + in-browser API (MiniSearch keyword search,
  query presets, simulated upload/reprocess, 5-rule mini re-validator, JS reconcile diff, CSV/JSON
  export, `localStorage` persistence). It is a snapshot viewer, not the backend; XLSX export and
  full validation are live-only.

## Architecture at a glance

![LedgerLens architecture](docs/assets/architecture.png)

```
Browser SPA ─HTTP/SSE─▶ nginx (:8088) ─▶ FastAPI /api/v1 (:8000) ─▶ PostgreSQL ParadeDB
                                           │ auth, docs, search,      (pg_search BM25 + pgvector)
                                           │ review, reconcile,       Redis (queue, cache,
                                           │ exports, stats, SSE      rate limits, pub/sub)
                                           ▼
                              Celery workers (doc queue, llm queue)
              ingest → parse/OCR → classify → extract (det + LLM fusion)
              → validate → index → completed | needs_review | failed
              blobs (content-addressed) · host llama.cpp (:8081) · fastembed ONNX (fallbacks)
```

Design/sequence: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · schema/ER: [docs/SCHEMA.md](docs/SCHEMA.md)
(`docs/assets/schema.png`) · pipelines + 18-rule table: [docs/PIPELINES.md](docs/PIPELINES.md) · API
contract: [docs/openapi.json](docs/openapi.json) (also served auth-gated at `/docs`).

## Quickstart

**Prerequisites:** Docker Engine with Compose v2; [`uv`](https://docs.astral.sh/uv/) (Python 3.12 is
pinned in `.python-version`); Node 20+ and npm for web dev/tests. Reference box: 16-core CPU,
~14–16 GB RAM. Optional local models (LLM + embeddings/reranker): ~6.6 GB download into
`~/models/ledgerlens` (gitignored).

```bash
git clone https://github.com/ibraramin/ledgerlens.git
cd ledgerlens
bash scripts/lib/ensure_env.sh   # deploy/.env + generated LL_JWT_SECRET/LL_ADMIN_PASSWORD (gitignored)
make up                          # builds + starts db, redis, api, worker, worker-llm, worker-beat, web
```

> `make up`'s own `ensure-env` step only copies `deploy/.env.example`; on a fresh clone run
> `scripts/lib/ensure_env.sh` first or compose stops on blank `LL_JWT_SECRET` / `LL_ADMIN_PASSWORD`.
> The Postgres password in the example is the documented local-dev value; the DB is bound to `127.0.0.1:5433`.

**Windows (candidate, unverified):** [`docs/WINDOWS.md`](docs/WINDOWS.md) — Tier B guide (Docker
Desktop for the containers + native `llama-server.exe`); Linux/Docker remains the only verified target.

**Open:**

| Service | URL / port |
|---|---|
| Web UI (nginx) | http://localhost:8088 |
| API docs (Swagger) | http://localhost:8000/docs (auth-gated when auth is on; `/health`, `/ready` are public) |
| PostgreSQL (ParadeDB 0.28.3 / PG 19) | 127.0.0.1:5433 |
| Redis | 127.0.0.1:6380 |

**Admin login:** read `LL_ADMIN_EMAIL` and `LL_ADMIN_PASSWORD` from the gitignored `deploy/.env`
(`grep '^LL_ADMIN_' deploy/.env`). The email defaults to `admin@ledgerlens.local`; the password is
a random 32-hex value generated on first run by `ensure_env.sh`. Never commit `deploy/.env`.

**Optional local models (LLM + embeddings/reranker):**

```bash
bash scripts/setup_models.sh --all   # llama.cpp b13604 CUDA build + Qwen3-4B Q4_K_M GGUF (~3.3 GB,
                                     # sha256-verified) + fastembed embed/rerank (~2.8 GB) ≈ 6.6 GB total
bash scripts/start_llm.sh            # llama-server on 127.0.0.1:8081; --stop to stop
                                     # Make wrappers: make models / make llm-start / make llm-stop
```

Models live in `~/models/ledgerlens` (never committed). Compose sets `LL_EXTRACTION_MODE=auto` and
points workers at `http://host.docker.internal:8081/v1`; without the server, documents complete on
the deterministic tier. If a Linux firewall blocks bridge→host loopback, `scripts/eval.sh` shows
the working pattern: run `worker-llm` with host networking and host DB/Redis/LLM URLs.

**Stop / logs:** `make down`, `make logs`.

**Local development & verification** (each script starts/cleans up its own compose stack):

| Command | What it does |
|---|---|
| `bash scripts/api_checks.sh` | db+redis up → `ruff check .`, `mypy ledgerlens`, `pytest -q` (377 tests) |
| `bash scripts/web_checks.sh` | `tsc --noEmit`, Vitest (326 tests / 26 files at P6), live + demo builds |
| `bash scripts/e2e.sh` | Playwright live journey (login/upload/review/search/reconcile/tokens) + demo journey; 24 screenshots |
| `bash scripts/auth_smoke.sh` | 401 matrix, refresh rotation + replay, token lifecycle, 429, `/metrics` gating |
| `bash scripts/alembic_check.sh` | `alembic upgrade head` + `alembic check` (no schema drift) |
| `bash scripts/eval.sh --suite smoke` | 16-doc generated mini-corpus, deterministic, no LLM; ≤2 min |
| `bash scripts/eval.sh --suite all --llm` | full deterministic pass + 180-doc hybrid sample, search eval, charts, renders `docs/EVALUATION.md` |
| `bash scripts/bench.sh` | API p95, 3× 1,000-page runs, 3 warm OCR repeats, 200-doc batch; renders `docs/BENCHMARKS.md` |
| `bash scripts/gates/task-gate.sh "<cmd>" ...` | runs a list of commands; any non-zero exit fails |

Other Make targets: `make api-lint`, `make api-test`, `make web-build` (`npm ci && npm run build`),
`make fixtures`, `make datasets`. Web dev: `cd apps/web && npm ci && npm run dev`; tests:
`npm run test -- --run`; typecheck: `npm run typecheck`.

**Configuration:** two templates cover different scopes:

- [`deploy/.env.example`](deploy/.env.example) → `deploy/.env` (gitignored; generated by
  `scripts/lib/ensure_env.sh`): compose-level settings — Postgres credentials
  (`POSTGRES_USER`/`POSTGRES_PASSWORD`/`POSTGRES_DB`, from which `deploy/docker-compose.yml`
  constructs the DB and Redis URLs), generated auth secrets/admin login (`LL_JWT_SECRET`,
  `LL_ADMIN_EMAIL`, `LL_ADMIN_PASSWORD`), and the optional overrides present in the template for
  embedding/rerank providers, search knobs, rate limits, recovery/GC timers, and DB
  pool/statement timeout. `deploy/.env` can also override compose-substituted values such as
  `LL_EXTRACTION_MODE` and `LL_LLM_*` (their defaults are set in `deploy/docker-compose.yml`).
- root [`.env.example`](.env.example) → `.env` for non-Docker local runs: app-side defaults
  including DB/Redis URLs for `127.0.0.1`, upload/OCR limits, extraction/LLM settings, validation
  thresholds, and test DB settings.

Neither template holds real secrets; `deploy/.env` and `.env` are gitignored and generated per
machine.

#### Bring your own cloud LLM key (optional)

Local Qwen via llama.cpp stays the default: when the `LL_LLM_*` vars are blank or unset, compose
uses the local llama.cpp server with no API key, and nothing changes unless you opt in.

1. In gitignored `deploy/.env` (template: [`deploy/.env.example`](deploy/.env.example)), set
   `LL_LLM_BASE_URL`, `LL_LLM_MODEL`, and `LL_LLM_API_KEY`. Any OpenAI-compatible endpoint works —
   no vendor is hardwired (generic examples: `https://your-endpoint.example/v1` with the default
   `LL_LLM_API_STYLE=chat_completions`, or the same base with `LL_LLM_API_STYLE=responses` for
   Responses-style `POST /responses` APIs). Optional: `LL_LLM_EXTRA_HEADERS` (JSON object of extra
   request headers) and `LL_LLM_SESSION_ID` (stable session/affinity id).
2. Recreate the stack: `docker compose -f deploy/docker-compose.yml up -d`.
3. Verify via the Settings page (shows model/style/host) or `GET /api/v1/system/info`
   (`llm.model`, `llm.api_style`, `llm.endpoint_host`); the key is never exposed.

Behavior: provider errors and timeouts fall back to deterministic extraction, so documents still
complete when a cloud endpoint fails. When a cloud endpoint is configured, document text is sent to
that endpoint ([docs/AI_DISCLOSURE.md](docs/AI_DISCLOSURE.md)).

Two ways to supply the key — the env vars above, or in the app: workspace **admins** can open
**Settings → LLM provider**, enter base URL / model / API style / key, and save (with an optional
**Test connection** probe). An app-saved provider overrides the env vars for all extraction;
**Clear saved settings** reverts to env. The key is then stored encrypted on this server only
(master key `LL_SETTINGS_ENC_KEY` in `deploy/.env`, generated by
`scripts/lib/ensure_env.sh`; when unset, app storage is disabled and env config applies) and is
never shown again — readback shows only a masked hint. Either way: never commit a real key, and
never paste it anywhere except `deploy/.env` or that admin-only Settings field.

Measured note: in the v1.1 ablation the cloud passes were incomplete versus local Qwen (DeepSeek
V4.1 Flash 33 hybrid invocations, Muse Ember 1.1 v2 2, versus 126 local — see
[docs/EVALUATION.md](docs/EVALUATION.md#v11-ablation--selectable-ocr-engines-and-cloud-providers-2026-12-24)).
Local stays the measured-best default; using a cloud provider is an operator choice.

## Measured results

All numbers below come from committed artifacts: `eval/reports/eval-latest.json` (seed 42, report
commit `004dc20`), rendered into [docs/EVALUATION.md](docs/EVALUATION.md), and
[docs/BENCHMARKS.md](docs/BENCHMARKS.md) from `eval/reports/perf-*.json`. Benchmark host: 16 logical
CPUs, x86_64, Python 3.12.14 (RTX 3050 4 GB laptop; GPU not used in the bench run). The evaluation
docs are drift-guarded (`eval.harness --check-report`, `render_benchmarks.py --check`).

### Extraction, validation, reliability

| Metric | Deterministic | Hybrid (Qwen3-4B) |
|---|---|---|
| Synthetic suite — macro exact / table exact | 0.999 / 99.4% | 0.998 / 96.7% |
| Full run — completion | 555/560 completed, 5 expected hostile rejections, 0 unexpected | 180/180 completed, 0 failures (126 live-LLM + 54 deterministic-only) |
| Overall macro exact / macro F1 | 0.667 / 0.766 | 0.797 / 0.859 |
| Shared 180-doc sample — exact / F1 / table exact | 0.679 / 0.776 / 65.6% | 0.797 / 0.859 / 71.1% |
| Table exact, full five-field GT corpora (InvoiceOCR-Synth + synthetic) | 63.9% | 71.1% |
| Validation seeded-anomaly detection / clean-doc FPR | 64/64 / 1/72 (1.4%) | 27/27 / 2/23 (8.7%) |
| Explicit-null hallucination | 0/52 slots | 0/17 slots |
| Prompt-injection leakage | 0 across 5 docs | 0 across 5 docs |
| Reconciliation (30 PDF↔XLSX pairs, 6 perturbed negatives) | P/R/F1/acc 1.0 | — |

The deterministic pass covers 375 public + 185 synthetic files (560 docs); the hybrid pass uses a
pre-registered 180-doc seed-42 sample (120 public + 60 synthetic, incl. all 5 injection docs) to
bound GPU time. The 5 expected rejections were empty file, magic-byte mismatch, corrupt PDF,
truncated PNG and blank PDF — each with a structured error code.

### Public datasets (honest numbers)

| Corpus (deterministic docs / hybrid sample) | Deterministic macro exact | Hybrid macro exact | License / handling |
|---|---|---:|---:|---|
| CORD-v2 (100 / 30) | 0.092 | 0.325 | CC-BY-4.0, not redistributed |
| SROIE (100 / 30) | 0.203 | 0.621 | CC-BY-4.0, not redistributed |
| InvoiceOCR-Synth (100 / 30) | 0.385 | 0.677 | CC-BY-4.0, not redistributed |
| Amazon ConfBench (75 / 30) | 0.093 | 0.150 | CC-BY-NC-4.0, eval-only, not redistributed |
| Synthetic suite (185 / 60) | 0.999 | 0.998 | generated by this project (generator committed) |

Public-dataset extraction is still low because their annotation schemas and layouts differ from the
canonical invoice rules: CORD receipts lack supplier/number/date/currency GT and print cash/change
amounts; SROIE mixes brand names with legal supplier names; InvoiceOCR-Synth images are dense and
often omit labels; ConfBench annotates `GrossTotal`/`Advertiser` where the model tends to read
`NetAmountDue`/agency. Table-exact scoring covers full five-field GT corpora only (partial-GT
corpora are scored field-by-field). Error analysis: [docs/EVALUATION.md](docs/EVALUATION.md#key-findings-and-error-analysis).

### Search (36 labeled queries, 185-doc synthetic corpus)

| Mode | MRR | nDCG@10 | p95 wall latency |
|---|---:|---:|---:|
| Keyword (BM25) | 0.9350 | 0.9189 | 26.93 ms |
| Semantic (pgvector) | 0.7806 | 0.7086 | 37.49 ms |
| Hybrid (RRF) | 0.8840 | 0.7989 | 54.76 ms |
| Hybrid + rerank (top 25) | 0.9167 | 0.8774 | 1385.53 ms |

Rerank buys ~+0.08 nDCG@10 over hybrid on this set but costs ~1.39 s CPU p95 (warm cross-encoder),
so it is **off by default** in the API/benchmark path; default-off search stays under the 300 ms
p95 target.

### Performance (16-CPU host, bench profile: extraction=never, hash embeddings, lexical reranker)

| Benchmark | Measured |
|---|---|
| 1,000-page digital PDF, API end-to-end | **3.12 s** median of 3 runs (range 2.91–3.14 s) |
| OCR pages/s (warm pool, 4 workers) | **2.137 pages/s** median of 3 (range 2.114–2.148) |
| 200-doc mixed batch (100 CSV + 100 one-page PDF) | **200/200 in 15.62 s** (12.8 docs/s, 0 failures) |
| API GET `/api/v1/documents` p95 | **44.88 ms** (0 errors) |
| API GET `/api/v1/documents/{id}` p95 | 49.32 ms |
| Search p95 keyword / semantic / hybrid | 130.86 / 58.16 / 82.56 ms |
| Upload acknowledgement p95 | **15.84 ms** |
| In-process pipeline peak RSS | 634.5 MB |
| OCR preprocessing ablation (30 seeded scans: 10 JPG, 9 PDF, 6 PNG, 5 TIFF) | line-item table exact **96.7% on vs 23.3% off** (0.661 vs 0.604 s/doc) |

Benchmark spreads vary with host load; earlier committed runs are listed in `docs/BENCHMARKS.md`.

### v1.1 ablation — selectable OCR engines and cloud providers (2026-12-24, branch work)

Post-v1.0.0 ablation on branch `feat/v1.1-provider-vision`; P7 headline numbers above are unchanged.
- **Specialist OCR (145 docs = SROIE 100 + synthetic scans 45):** RapidOCR stays default (SROIE
  0.2025 exact / 0.2152 F1, synthetic 0.9972, table 44/45); GLM-OCR after the HTML-table fix
  (22/45 tables, synthetic 0.4916) and PaddleOCR-VL (2/45 tables, synthetic 0.8663) did not beat it.
- **Cloud text LLM on the 180-doc hybrid sample (P7 local-Qwen baseline: 0.797 exact / 0.859 F1 /
  table 71.1% with 126 hybrid invocations):** DeepSeek V4.1 Flash 0.7063 / 0.7968 / table 60/90 with
  only 33 hybrid invocations; Muse Ember 1.1 v2 0.6793 / 0.7763 / table 59/90 with only 2 — both
  **incomplete passes** (most docs stayed deterministic), so not comparable to the baseline.
- **Vision probes (30 SROIE docs, image-direct):** DeepSeek 2/30 completed (28 empty responses);
  Muse Ember 1.1 0/30 (30 empty responses after the strict Responses-schema fix; pre-fix 30×
  HTTP 400).
- Methods, tables, limits and traceability: [docs/EVALUATION.md](docs/EVALUATION.md#v11-ablation--selectable-ocr-engines-and-cloud-providers-2026-12-24)
  · runbook [docs/evidence/v11/RUNBOOK.md](docs/evidence/v11/RUNBOOK.md) · ADR-0006. Raw artifacts
  live only under `/var/tmp/opencode/v11/` (not committed).

Artifacts: [docs/EVALUATION.md](docs/EVALUATION.md) · [docs/BENCHMARKS.md](docs/BENCHMARKS.md) ·
[eval/reports/eval-latest.json](eval/reports/eval-latest.json) ·
[docs/evidence/p7/VERIFICATION.md](docs/evidence/p7/VERIFICATION.md) · charts in `docs/assets/eval/`.

## Deliverables map

| # | Deliverable | Where |
|---|---|---|
| 1 | Git repository | https://github.com/ibraramin/ledgerlens (spec, plans, ADRs and evidence in `docs/`) |
| 2 | README + setup | this file; [docs/TESTING.md](docs/TESTING.md); `deploy/.env.example` |
| 3 | Architecture + DB schema | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/SCHEMA.md](docs/SCHEMA.md), `docs/assets/architecture.png`, `docs/assets/schema.png` |
| 4 | Working backend API + frontend | `apps/api` (FastAPI, [docs/openapi.json](docs/openapi.json)), `apps/web` (SPA + static Pages demo) |
| 5 | PDF/image/Excel/CSV pipelines | `apps/api/ledgerlens/pipeline/`, `apps/api/ledgerlens/ai/`, [docs/PIPELINES.md](docs/PIPELINES.md) |
| 6 | Automated tests + results | `apps/api/tests` (377), `apps/web` Vitest (326 / 26 files) + Playwright `apps/web/e2e/`, [docs/TESTING.md](docs/TESTING.md), CI workflow |
| 7 | Evaluation report with measured metrics | [docs/EVALUATION.md](docs/EVALUATION.md), [docs/BENCHMARKS.md](docs/BENCHMARKS.md), `eval/reports/` |
| 8 | Recorded walkthrough | [walkthrough.mp4](https://github.com/ibraramin/ledgerlens/releases/download/v1.0.0/walkthrough.mp4), [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) |
| 9 | AI prompts + AI-assisted development disclosure | [docs/PROMPTS.md](docs/PROMPTS.md), [docs/AI_DISCLOSURE.md](docs/AI_DISCLOSURE.md), `apps/api/ledgerlens/ai/prompts/` |

Full traceability (brief Tasks 1–7, requirements → code → tests → evidence):
[docs/DELIVERABLES.md](docs/DELIVERABLES.md).

## Repository map

```
apps/api/    FastAPI + Celery backend (Python 3.12, uv), 377 tests, Alembic migrations
  ledgerlens/pipeline/   ingest, pdf, images, tabular, classify, deterministic, fuse, validate,
                         indexing, search, reconcile, recovery, tasks
  ledgerlens/ai/         ocr.py, llm.py, prompting.py, schema.py, embeddings.py, prompts/
  ledgerlens/security/   passwords (argon2id), tokens, auth, admin seed
  ledgerlens/api/routes/ documents, extraction, search, reconciliations, exports, stats, jobs,
                         events (SSE), auth, tokens, admin, health
apps/web/    Vite 6 + React 18 + TypeScript strict + Tailwind v4 + TanStack Query SPA
  src/demo/            in-browser snapshot API (MiniSearch, presets, mini validator)
  public/demo/         committed snapshot: snapshot.json + originals + page images
  e2e/                 Playwright live + demo specs
deploy/      docker-compose.yml, Dockerfile.api, Dockerfile.web, nginx.conf, .env.example
eval/        datasets/, synth/ (generator), harness/, reports/, search_eval_synth.json
scripts/     setup_models.sh, start_llm.sh, eval.sh, bench.sh, checks, smokes, gates/, lib/
docs/        NORTH-STAR, spec, plans/, adr/, ARCHITECTURE, SCHEMA, PIPELINES, PROMPTS, EVALUATION,
             BENCHMARKS, TESTING, SECURITY, AI_DISCLOSURE, WALKTHROUGH, DELIVERABLES, openapi.json,
             evidence/p1..p8/, evidence/v11/RUNBOOK.md, assets/{screenshots,eval}/
state/       session-state.json, handoff (project memory)
```

Screenshots committed under `docs/assets/screenshots/`: `dashboard`, `upload`, `document-detail`,
`review-queue`, `search`, `reconcile`, `jobs`, `settings-dark`, `mobile`, `demo-dashboard`.

## Security & AI disclosure

- **Local-first by default:** no cloud LLM/OCR keys; the default compose stack binds every port to
  `127.0.0.1` and is a laptop deployment profile (TLS termination and secret rotation are out of
  scope, ADR-0004).
- **Auth on by default** (`LL_AUTH_DISABLED=false`): argon2id password hashes, 15-min HS256 access
  JWT + single-use rotating refresh (Redis `jti` claim), logout revocation, seeded admin rotated
  when the env password changes. Public endpoints are only `/health`, `/ready`,
  `/api/v1/system/info`, `/auth/login`, `/auth/refresh`; `/docs`, `/openapi.json`, `/metrics`, SSE
  and page images are gated. API tokens store only a SHA-256 digest + display prefix, enforce
  `read`/`write` scopes, and cannot manage tokens.
- **Rate limits:** login 10/min per trusted client IP (`X-Real-IP`/right-most `X-Forwarded-For`),
  upload 20/min, default 120/min; `429 RATE_LIMITED` + `Retry-After`; fails open if Redis is down.
- **Upload hardening:** extension allowlist + magic-byte checks, two-phase upload, size/page/pixel/
  zip/row caps, formulas read as data only, encrypted/corrupt PDFs rejected structurally, sanitized
  basenames, content-addressed blob keys with path-escape rejection.
- **Prompt-injection defense:** document text is fenced in `<<<UNTRUSTED_DOCUMENT>>>`, instruction-
  like lines (including split continuation lines) are redacted before prompting, LLM output is
  constrained to strict JSON schema and re-validated, and the evidence gate rejects values not tied
  to a supporting page bbox. Tested with a real injected PDF + malicious mocked LLM proposing fake
  supplier/total (rejected; deterministic values kept). Line redaction is a heuristic, not a proof.
- **Secrets & logging:** server secrets via env (`deploy/.env`, gitignored) — the one exception is an
  optional admin-entered cloud LLM key (Settings → LLM provider), stored encrypted on this server
  under the `LL_SETTINGS_ENC_KEY` master key and never returned by the API; JSON logs redact Bearer
  tokens, API tokens, JWTs and password fields; request logs omit bodies and query strings; datasets,
  models and blobs are gitignored.
- **AI-assisted development is disclosed:** built with AI coding assistance, with in-repo specs,
  plans, ADRs, tests, review evidence and measurements. Runtime AI defaults to local open-weight
  models only (an operator-configured cloud LLM endpoint is the opt-in exception — see
  “Bring your own cloud LLM key” above): RapidOCR (PP-OCR ONNX), Qwen3-4B-Instruct-2507 via
  llama.cpp, embeddinggemma-300m, bge-reranker-base.

Read more: [docs/SECURITY.md](docs/SECURITY.md) · [docs/AI_DISCLOSURE.md](docs/AI_DISCLOSURE.md) ·
[docs/PROMPTS.md](docs/PROMPTS.md).

## Limitations & non-goals

- **Single workspace:** every authenticated user sees all documents; role checks only gate
  `/api/v1/admin/stats`. Multi-tenant access control is out of scope.
- **Web tokens in `localStorage`:** protected by CSP and React escaping, but a compromised browser
  session equals a stolen bearer token until expiry/revocation (tokens never appear in asset URLs).
- **Redis-dependent state:** refresh revocation lives in Redis (not durable across a flush); the
  rate limiter fails open when Redis is down and is not a DDoS shield.
- **Static Pages demo limits:** a committed snapshot + browser shim — 10 demo documents, simulated
  upload/reprocess, MiniSearch + presets instead of BM25/pgvector, a 5-rule mini re-validator
  instead of the 18-rule registry, CSV/JSON export only (XLSX rejected), stub session (not a
  security boundary).
- **Evaluation scope:** hybrid results use a pre-registered 180-doc sample (full deterministic pass
  covers 560); only record 0 of multi-record documents is scored; preprocess ablation is n=30
  synthetic scans; the synthetic suite is template-generated (optimistic vs real scans); hybrid
  clean-doc FPR 2/23 comes from OCR noise.
- **Public dataset accuracy is low and reported as measured** ([docs/EVALUATION.md](docs/EVALUATION.md));
  their schemas/layouts do not match the canonical rules, and ConfBench is eval-only (CC-BY-NC-4.0).
- **Rerank cost:** warm cross-encoder p95 ~1.39 s on CPU, default off. Benchmarks run with extraction
  disabled, hash embeddings and lexical reranker; timings vary with host load (ranges in the reports).
- Non-goals per [docs/NORTH-STAR.md](docs/NORTH-STAR.md): multi-tenant SaaS billing, training or
  fine-tuning models, cloud API dependency, mobile app, real-time collaboration.

## License & acknowledgments

- **Code:** MIT — see [LICENSE](LICENSE).
- **Datasets — not redistributed:** raw files live in gitignored `eval/data/`; sources, splits,
  licenses and checksums are in [eval/manifest.json](eval/manifest.json) and
  [eval/datasets/README.md](eval/datasets/README.md). Thanks to the authors and maintainers of
  **CORD-v2** (CC-BY-4.0), **ICDAR2019-SROIE** (CC-BY-4.0), **InvoiceOCR-Synthetic** (CC-BY-4.0)
  and **Amazon ConfBench** (CC-BY-NC-4.0, eval-only). The synthetic suite is generated by this
  project's committed generator (`eval/synth/generate.py`).
- **Models & tools:** Qwen3-4B-Instruct-2507, embeddinggemma-300m, bge-reranker-base, RapidOCR /
  PP-OCR, llama.cpp, ParadeDB (pg_search + pgvector), FastAPI, Celery, PostgreSQL, Redis, PyMuPDF,
  openpyxl, Vite, React, TanStack Query, PDF.js, MiniSearch, Recharts, Playwright, Vitest, uv.
