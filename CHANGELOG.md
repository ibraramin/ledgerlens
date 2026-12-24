# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer.

## [Unreleased]

### Fixed (2026-12-24 — v1.1 panel-nits follow-up, `a418313`)
- **Compose override password handling**: `scripts/walkthrough.sh` now writes the literal
  `${POSTGRES_PASSWORD}` (escaped in its unquoted heredoc, as in `scripts/eval.sh`) for compose
  interpolation instead of expanding the secret into the override file; the override is
  `chmod 600` (retained documented output, now secret-free). `scripts/smoke_extract.sh` drops
  its `:-ledgerlens` fallback (base compose already requires `POSTGRES_PASSWORD`), `chmod 600`,
  and removes its override file on cleanup.
- **Dead code**: removed the unused `_remaining_page_budget` helper from `ai/ocr.py` (no callers).
- **Test**: added `test_responses_reasoning_only_output_is_invalid_json` — a Responses reply
  containing only reasoning items (even with valid JSON in `reasoning_text`) yields
  `llm_invalid_json` with empty `raw_text`, never surfaced as assistant text.

### Added (2026-12-24 — v1.1 branch work: provider config, selectable OCR engines, benchmark ablation)
*Merged to `main` 2026-12-24 (fast-forward `d294ff0..20cc825`; tag `v1.0.0` untouched).*
- **Generic OpenAI-compatible LLM provider config** (`70329de`): `LL_LLM_API_STYLE`
  (`chat_completions` default or `responses`), optional `LL_LLM_EXTRA_HEADERS` (JSON object,
  invalid → `{}`), `LL_LLM_SESSION_ID` sent as `x-session-id` (generated when blank);
  `OpenAICompatibleProvider` posts `/responses` with `instructions`/`input`/`text.format.json_schema`
  for `responses`; the local llama.cpp Qwen3-4B defaults remain unchanged and no vendor is
  hardwired. Config normalisers in `config.py` (`LLM_API_STYLES`, `normalize_llm_api_style`,
  `parse_llm_extra_headers`), tests in `tests/test_llm.py`.
- **Selectable OCR engines with per-page fallback** (`cc1e156`, ADR-0006): `LL_OCR_ENGINE` =
  `rapidocr` (default) | `glm_ocr` | `paddleocr_vl`; `LL_OCR_ENGINE_FALLBACK` defaults to
  `rapidocr` (blank disables); `LL_OCR_VLM_BASE_URL`/`MODEL`/`API_KEY` config. `ai/ocr_vlm.py`
  adds GLM-OCR (OpenAI-compatible `/v1` chat or native Ollama `/api/chat`) and PaddleOCR-VL
  (OpenAI-compatible chat), markdown/HTML-table/JSON-block parsing to OCR lines, cache identity
  per engine/model/prompt/protocol; `ai/ocr.py` dispatches remote engines direct with the rendered
  page PNG and records `engine_requested`/`engine_used`/`fallback`/`fallback_reason`.
- **OCR HTML-table parsing fix** (`d66ea47`): GLM-OCR HTML/markdown table output is converted to
  column runs and line breaks; v1.1 rerun lifted synthetic table exact from 0/45 to 22/45.
- **Responses-API strict schema variant** (`85b06df`): `ai/schema.py::responses_strict_schema`
  derives a schema with `additionalProperties: false` on every object and `field_refs` enumerated
  over the 13 scalar field paths; used by `ai/llm.py` responses style and the vision probe. Fixes
  the Responses HTTP 400 `additionalProperties` rejection; Muse v2 still returned only 2 hybrid
  invocations (incomplete pass, unresolved).
- **v1.1 eval prep + runbook** (`e37c761`): `scripts/eval.sh` `--cloud-llm` / `--ocr-pass` flags,
  corpus/scanned/ID filters, `--label`/`--out`/`--dry-run`, `scripts/lib/v11_preflight.sh` key/URL
  validation (names only), env pass-through, `tests/test_eval_v11.py`, `docs/evidence/v11/RUNBOOK.md`.
- **Harness-only cloud vision probe** (`def371d`): `eval/harness/vision_probe.py` (render page 1 at
  150 DPI, multimodal request with app prompt + schema for `chat_completions`/`responses`, score
  with existing metrics, raw `ledgerlens-eval-raw/1` output) + `tests/test_vision_probe.py`.
- **v1.1 ablation measured** (single seed-42 runs; raw artifacts local-only under
  `/var/tmp/opencode/v11/`, not committed): specialist OCR on 145 docs (RapidOCR default retained:
  SROIE 0.2025 exact / 0.2152 F1, synthetic 0.9972, table 44/45; GLM post-fix SROIE 0.1958,
  synthetic 0.4916, table 22/45; PaddleOCR-VL SROIE 0.0400, synthetic 0.8663, table 2/45); cloud
  text LLMs on the 180-doc hybrid sample were **incomplete passes** — DeepSeek V4.1 Flash 0.7063 /
  0.7968 / table 60/90 with only 33 hybrid invocations, Muse Ember 1.1 v2 0.6793 / 0.7763 / table
  59/90 with only 2 (local Qwen P7 baseline 0.797 / 0.859 / 71.1% with 126); vision probes completed
  2/30 (DeepSeek, 28 `empty_content`) and 0/30 (Muse v2, 30 `empty_content`; pre-fix 30× HTTP 400).
  Docs: `docs/EVALUATION.md` v1.1 section, README results summary, `docs/PIPELINES.md`,
  `docs/AI_DISCLOSURE.md`, `docs/adr/0006-selectable-ocr-engines-and-provider.md`.

### Added (2026-12-24 — P8 delivery: docs, CI, Pages demo, walkthrough, release)
- **Documentation set:** rewritten `README.md` (pitch, quickstart, measured results, deliverables,
  limitations); `docs/ARCHITECTURE.md` + Graphviz source/PNG/SVG (`docs/assets/architecture.*`,
  optional pipeline diagram); `docs/SCHEMA.md` + ER source/PNG/SVG (`docs/assets/schema.*`, 14
  tables, data dictionary, index rationale, migration history); `docs/PIPELINES.md` (formats, OCR,
  spreadsheets, tiered extraction/fusion, 18 validation rules, search, reconciliation, recovery);
  `docs/PROMPTS.md` + `docs/AI_DISCLOSURE.md`; `docs/WALKTHROUGH.md`; `docs/DELIVERABLES.md`
  (deliverables 1–9 and Tasks 1–7 mapped to artifacts + evidence); MIT `LICENSE` with dataset scope
  note; committed UI screenshots under `docs/assets/screenshots/`; `docs/TESTING.md` CI section.
- **CI:** `.github/workflows/ci.yml` — backend job (ParadeDB PG19 + Redis service containers, ruff,
  mypy, 315 pytest, evaluation-report drift check, benchmark-report drift check,
  `scripts/delivery_check.sh --local`) and web job (Node 22, `npm ci`, typecheck, Vitest, live +
  demo builds).
- **GitHub Pages demo:** `.github/workflows/pages.yml` builds `VITE_DEMO=true` and deploys the
  static snapshot to https://ibraramin.github.io/ledgerlens/; `apps/web/playwright.config.ts`
  accepts `PW_DEPLOYED_URL` so the demo E2E runs against the deployed site without a local preview
  server.
- **Walkthrough video:** `scripts/walkthrough.sh`, `scripts/walkthrough_video.py`,
  `apps/web/scripts/walkthrough.mjs` record the real local compose stack with Playwright
  (1440×900, visible cursor, chapter captions), synthesize chapter-timed narration with espeak-ng,
  assemble an H.264/AAC MP4 with ffmpeg and commit the poster; the MP4 is attached to GitHub
  Release `v1.0.0` and linked from README/WALKTHROUGH.
- **Delivery checks:** `scripts/delivery_check.sh` (`--local`: deliverable files, markdown links,
  README front-door links, 9 deliverables + 7 tasks checklist, placeholder/secret/dataset/model
  hygiene, workflow YAML; optional `WALKTHROUGH_VIDEO` ffprobe checks; `--live`: public repo,
  Pages HTTP 200 + snapshot, latest CI run green on HEAD and latest Pages run green, release asset, remote tag,
  `origin/main` == HEAD, clean tree).
- **Public release:** public repository `ibraramin/ledgerlens` with CI + Pages enabled; annotated
  tag `v1.0.0` and GitHub Release with walkthrough asset; `docs/evidence/p8/` verification and
  screenshot review. `docs/NORTH-STAR.md` marked confirmed with current stage updated (founder
  approval, 2026-12-24).
- **Fixed (P8 round-1 review panel, commit `8ecba20`):** corrected README environment-template
  description, removed the non-existent compose profile claim in `AI_DISCLOSURE.md`, aligned the
  PIPELINES retry backoff formula with `ai/llm.py`, fixed the ARCHITECTURE repo map (`ocr` under
  `ai/`); hardened `delivery_check.py` (`.env.*` detection, missing CI/Pages run failure, tag
  ancestry check, MP4 status check without loading the body) and `walkthrough.sh` partial-start
  teardown. Tag/release `v1.0.0` re-cut at `8ecba20` (asset unchanged).
- **Fixed (delivery defects caught by the first CI runs, no product behaviour change):** the broad
  `.gitignore` rule `data/` had silently ignored `apps/web/src/data/{DataContext,liveApi,liveApi.test,
  mode}.ts*` (restored; ignore is now root-only `/data/`; `delivery_check.sh --local` fails on any
  ignored/untracked source or doc file); two probe tests depended on host-only
  `/var/tmp/opencode/p2probe-*` files (now pytest `tmp_path`). CI also surfaced the expected
  untracked-evidence failure until `docs/evidence/p8/*` and this entry were committed.

### Added (2026-12-24 — P7 evaluation corpus, harness, reports & benchmarks)
- **Corpus adapters + synthetic suite:** `eval/datasets/adapters.py` normalizes the existing 375
  public files / GT (CORD 100, SROIE 100, InvoiceOCR-Synth 100, ConfBench 75; absent GT fields
  excluded per ADR-0005; detects InvoiceOCR-Synth's JPEG-under-`.png` files and uploads with the
  sniffed `.jpg` extension). `eval/synth/generate.py` (seed 42) generates 150 core invoices across
  10 layouts (digital PDF, scanned/degraded PDF/images JPG/PNG/TIFF, XLSX multi-sheet/flat, CSV), 8 anomaly
  types, 5 prompt-injection docs, 30 PDF↔XLSX pairs (6 perturbed negatives), 5 hostile/edge files,
  and unique subtle page hash patterns; generator/spec committed, corpus stays gitignored under
  `eval/data/`.
- **Harness + evaluation:** `eval/harness/` API-driven runner (isolated `ledgerlens-eval` compose
  project, generated env via `ensure_env.sh`, local API token, optional host llama-server, fresh
  volumes), metrics module (normalized-exact/fuzzy accuracy, P/R/F1, line-item field F1/table
  exact, explicit-null hallucination, injection leakage, validation detection/FPR, reconciliation
  confusion, timing), report merge, PNG charts, and `--check-report` docs drift guard.
  `scripts/eval.sh --suite smoke|public|synthetic|all [--llm]`; `scripts/preprocess_ablation.py`.
  Search eval `eval/search_eval_synth.json` (36 labeled queries, MRR/nDCG@10: keyword 0.9350/0.9189,
  semantic 0.7806/0.7086, hybrid 0.8840/0.7989, hybrid+rerank 0.9167/0.8774).
- **Measured results (committed report `eval/reports/eval-latest.json`):**
  deterministic full — **555 completed / 0 unexpected failures / 5 expected hostile rejections**;
  hybrid — **180 completed / 0 failures** (126 live-Qwen hybrid, 54 deterministic-only). Synthetic
  suite exact/table: deterministic 0.999 / 99.4%, hybrid 0.998 / 96.7%. Validation detection
  **64/64** deterministic (FPR 1/72 = 1.4%), **27/27** hybrid (FPR 2/23 = 8.7%; paired sources
  counted once in detection, all paired docs excluded from clean FPR). Hallucination 0/52 and
  0/17 explicit-null slots; injection leakage 0/5 docs after hardening. Reconciliation 30 pairs:
  P/R/F1/accuracy 1.0. Table-exact (GT-present fields only; full five-field line-item GT corpora:
  InvoiceOCR-Synth + synthetic) 63.9% deterministic / 71.1% hybrid; synthetic alone 99.4% / 96.7%.
  Public datasets reported honestly with GT-coverage caveats (CORD/SROIE/InvoiceOCR-Synth/
  ConfBench; hybrid raises shared-sample macro exact 0.679 → 0.797, table exact 65.6% → 71.1%).
- **Benchmarks:** `scripts/bench_api.py` now runs three 1,000-page API runs (final median 3.12 s,
  range 2.91–3.14 s; earlier runs 2.86 s), a 200-doc mixed batch (final 200/200 in 15.62 s, 12.8
  docs/s; earlier fast run 5.49 s — host-load variance), and `bench_ingest.py` runs three warm OCR
  repeats (median 2.137 p/s, range 2.114–2.148) plus peak RSS 634.5 MB; `render_benchmarks.py`
  renders and verifies `docs/BENCHMARKS.md`. Preprocess ablation (30 scans across PDF/JPG/PNG/TIFF):
  line-item table exact 96.7% on vs 23.3% off (0.661 vs 0.604 s/doc) — default retained.
- **Defects found by evaluation and fixed:** daemonic Celery OCR children cannot spawn the OCR
  process pool (in-process watchdog fallback now used); real LLM queue calls now wait with
  `celery.result.allow_join_result()`; instruction-like untrusted lines are redacted before
  prompting/evidence mapping (blocks direct + split-line injection); tabular synonym coverage
  extended (`Receipt No`, `Invoice Num`, `Date of Issue`, `Date Billed`, `Issued By`, `Invoice To`,
  `HST`, `Total Payable`, `Total Before Tax`); line-item sort key handles mixed missing fields.
- **Docs/tests:** `docs/EVALUATION.md` (method, licenses, measured tables, error analysis,
  limitations), `docs/TESTING.md`, updated `docs/SECURITY.md`, evidence `docs/evidence/p7/`
  (`VERIFICATION`, `SCREENSHOT-REVIEW`), charts `docs/assets/eval/*.png`; 29 new backend tests
  (315 total) incl. `test_eval_metrics`, `test_eval_corpus`, `test_eval_harness`,
  `test_plan7_eval_fixes`; final gate **PASS 4/4** `gate-20261224-051608.log` (ruff/mypy clean,
  315 pytest, eval smoke OK, BENCH OK, eval docs check OK). All review panel lanes approved
  (R1/R2/R3 + Q1/Q2/Q3) with zero unresolved blocking findings.

### Added (2026-12-23 — P6 security, reliability & performance hardening)
- **Auth (JWT + API tokens):** argon2id passwords (`argon2-cffi`), HS256 access tokens (15 min) +
  single-use rotating refresh tokens (7 d) with Redis `jti` revocation, `POST /api/v1/auth/login`,
  `/auth/refresh`, `/auth/logout`, `GET /auth/me`, idempotent admin seeding from `LL_ADMIN_EMAIL` /
  `LL_ADMIN_PASSWORD`, `LL_JWT_SECRET` (ephemeral fallback with warning). Secure-by-default
  (`LL_AUTH_DISABLED=false`); public allowlist only `/health`, `/ready`, `/api/v1/system/info`,
  `/auth/login`, `/auth/refresh`; docs/OpenAPI/SSE/page images/metrics all auth-gated. API tokens
  `ll_<prefix>_<secret>` stored as SHA-256 + prefix, plaintext shown once, list metadata, revoke
  (idempotent), scopes/expiry/last-used throttling, ownership checks. `require_metrics_access`
  accepts `LL_METRICS_TOKEN` or any valid principal.
- **Web auth:** real login/refresh/logout in `AuthContext` (`src/auth/session.ts` single-flight
  refresh, expiry pro-active refresh, localStorage `ledgerlens.auth.v1`), 401 refresh+retry in
  `authorizedFetch`, `useAssetUrl` resolves protected original/page-image assets via authenticated
  fetch → `blob:` URLs (no tokens in URLs), functional Settings **API tokens** card (create → shown
  once, list status, revoke) + session card, updated login copy, Playwright live auth journey.
- **Rate limiting:** Redis Lua sliding-window middleware — login 10/min (IP), upload 20/min,
  default 120/min (bearer digest/IP); `429 RATE_LIMITED` + `Retry-After` + `X-RateLimit-*`;
  fail-open with warning when Redis is down; `LL_RATE_LIMIT_ENABLED` toggle.
- **Observability:** structlog JSON logs with request_id + redaction processor (Bearer tokens,
  API tokens, password/secret keys masked), `http_request` access lines (no bodies/query strings),
  traceable `X-Request-Id`; Prometheus `/metrics` (request count/latency histograms by route
  template, pipeline stage durations, OCR pages, LLM calls/latency, job/document status gauges).
- **Reliability:** Celery `acks_late`, `reject_on_worker_lost`, prefetch 1, soft/hard time limits
  (`SoftTimeLimitExceeded` → `TIMEOUT`), transient DB errors retried with exponential backoff +
  jitter (bounded attempts, claim released to queued), `worker` recorded on jobs; beat-driven
  stale-claim recovery (`processing` lease expiry → requeue or `STALE_CLAIM` failure) and orphan
  blob + `.part` GC after grace; dedicated single-concurrency `llm` queue (compose `worker-llm`,
  `LL_LLM_QUEUE_ENABLED=true`, graceful `llm_queue_unavailable` deterministic fallback);
  `worker-beat` service; configurable DB pool + `statement_timeout`; Redis-down read degradation
  verified.
- **Hardening & docs:** API security headers (`nosniff`, `DENY`, referrer-policy, `no-store`),
  CORS allowlist tests, path-traversal/oversize/too-many-files tests, full-pipeline prompt-injection
  test with a malicious mocked LLM (evidence gate rejects injected values), nginx CSP `connect-src
  'self' blob:` for authenticated asset/PDF fetching; `docs/SECURITY.md` (auth model, tokens, rate
  limits, hardening, prompt-injection defense, AI disclosure, residual risks).
- **Performance:** `scripts/bench_api.py` + `scripts/bench.sh` (authenticated concurrent reads,
  search p95, duplicate upload ack, 1,000-page digital PDF end-to-end) + `scripts/render_benchmarks.py`
  renders/verifies `docs/BENCHMARKS.md` against `eval/reports/perf-*.json`.
- **Test/ops scripts:** `scripts/auth_smoke.sh` (fresh compose: 401 matrix → login → refresh rotation
  → token lifecycle → upload → search → metrics gating → login 429 → revoke/logout);
  `scripts/lib/api_curl.sh` lazy admin login for existing smoke scripts + auth-aware
  `build_demo_snapshot.py`; tests +43 backend (285 total) and +17 web (326 total).
- **Panel hardening (fix `4dc7596`):** enforced API-token `read`/`write` scopes + tokens barred from
  token management; admin-only `/api/v1/admin/stats` (403 tests); atomic refresh `SET NX` claim;
  trusted-IP-only login rate limit (`X-Real-IP` / right-most XFF, forged Bearer ignored); seed
  rotates admin password hash/role/active; GC serialised with uploads via Postgres advisory lock +
  blob-reuse mtime touch; cross-tab refresh preserves winner; API `GZipMiddleware` JSON gzip; Celery
  worker event heartbeat + derived hard time limit; per-machine secrets generated into gitignored
  `deploy/.env` by `scripts/lib/ensure_env.sh` (no committed working defaults); bare-JWT log
  redaction; bounded asset URL cache; `alembic_check.sh` added to the 6-command gate.

### Added (2026-12-23 — P5 frontend product + static demo snapshot)
- **Web stack:** Vite 6 + React 18 + TypeScript strict + Tailwind v4 tokens (dark/light, WCAG AA
  checked) + React Router 7 (BrowserRouter live, HashRouter demo) + TanStack Query 5 + lucide-react
  + recharts 3 + lazy `pdfjs-dist` 6 + MiniSearch 7 (demo) + Vitest/Testing Library.
- **Design system & shell:** local UI primitives (Button, Badge, Card, Field/Input/Select/Textarea/
  Checkbox, accessible Dialog/ConfirmDialog, Toast live regions, Skeleton, Tabs, ConfidenceChip,
  StatusBadge, SeverityBadge, FormErrorSummary, Empty/Error states, PageHeader), AppShell
  (sidebar/topbar/mobile drawer, theme toggle, demo banner, skip link), Login page with local
  preview auth + P6 Bearer-token seam (`Authorization`, 12 h expiry, `RequireAuth`).
- **Pages:** Dashboard (KPIs linking to filtered views, 14-day volume + severity charts with data
  table alternatives, top suppliers, recent docs, system status, first-run onboarding); Upload
  (dropzone, validation, batch name, duplicates, tracked queue with fetch-SSE + polling fallback,
  stage stepper, reprocess); Documents (URL-synced FR-5 filters, chips, sortable windowed table,
  bulk reprocess/delete, CSV/XLSX/JSON export, pagination, mobile cards); Document detail (lazy
  PDF.js canvas / image / spreadsheet viewer, normalized bbox evidence overlay linked to fields and
  `Source: page N`, editable scalar form + line-items editor with confidence chips and math hint,
  findings resolve/ignore with required note, history timeline, raw text, approve/reprocess/delete/
  JSON export/original file/reconcile link, multi-record selector, URL state); Review queue
  (composite listbox j/k/Enter/a/? shortcuts, source-thumbnail preview, confidence chips, findings,
  409 blocking guidance); Search (keyword/semantic/hybrid, rerank, FR-5 filters with `YYYY-MM-DD`
  validation, highlighted snippets, score labels, ranking details, cursor “Load more”, degraded/
  reranked notices); Reconcile (auto-match + manual pair, record indexes, report list, field diff
  with status-aware “How compared”, line-item pairs/unmatched); Jobs (filters, detail dialog,
  retry, reprocess document, bulk reprocess failed); Settings (system info, health/ready, P6 tokens
  placeholder, appearance); 404 recovery.
- **Demo snapshot mode:** `scripts/build_demo_snapshot.py` + `scripts/build_demo.sh` export a real
  backend snapshot (10 fixture docs incl. failed `truncated.pdf`, 4 needs-review, 1 reconciliation,
  10 jobs, 19 semantic/hybrid presets, page images + originals, 3.5 MB) → `public/demo/`;
  `src/demo/**` in-browser `LedgerApi` (MiniSearch keyword + presets, FR-5 filters, simulated
  upload/reprocess pipeline, client re-validator for 5 rules, reconcile diff + CROSS_DOC finding,
  approve/resolve/delete, CSV/JSON export with formula neutralization, localStorage persistence,
  reset); `VITE_DEMO=true` build with hash routes, CSP meta, banner + reset.
- **Backend seams (Option A):** `DELETE /api/v1/documents/{id}` (204/404/409, cascade, blob cleanup),
  extended `GET /documents` FR-5 filters + `sort`/`order`, `GET /api/v1/system/info` (secret-free),
  regenerated `docs/openapi.json`, 6 tests (242 backend tests total).
- **Security/deploy:** nginx CSP + `/ready` proxy, Vite demo meta-CSP plugin, base `/` live vs `./`
  demo, PDF.js `.mjs` worker via same-origin blob URL (`worker-src 'self' blob:`), no inline scripts.
- **Tests/E2E:** Vitest 22 files / 309 tests; Playwright live journey (10 tests) + demo snapshot
  journey (1 test) with 24 screenshots; `scripts/web_checks.sh`, `scripts/e2e.sh`; evidence
  `docs/evidence/p5/{RESEARCH,VERIFICATION,SCREENSHOT-REVIEW}.md`; parallel panel R1/R2/R3/Q1/Q2
  APPROVED after fixes.

### Added (2026-12-22 — P4 data layer, hybrid search, reconciliation, exports, stats, jobs, SSE)
- **Schema migration `b3c4d5e6f7a8`:** `document_chunks` (pgvector `vector(768)`, HNSW cosine, generated
  `tsv` + GIN, ParadeDB BM25 index), `batches`, `reconciliations`, `users`, `api_tokens` (schema only),
  `documents.{batch_id,uploaded_by,language,search_vector}` (generated from metadata search text),
  trigram GIN indexes on normalized supplier/invoice number, review-state/currency/status indexes;
  `pg_trgm` extension; `alembic check` clean.
- **Indexing stage:** deterministic page-aligned chunker (~400 tokens, 60 overlap), cached batched
  embeddings via fastembed `google/embeddinggemma-300m` 768d (hash fallback when models absent),
  chunk-level `processed_cache`, `document.indexed` event, `documents.search_vector` refresh.
- **Hybrid search** `GET /api/v1/search`: BM25 (`pg_search` `|||` + `pdb.score`), semantic pgvector
  cosine (`<=>`), RRF k=60 over document-level ranked lists, optional cross-encoder rerank top-K,
  snippets, matched page, score breakdown, all FR-5 filters, keyset cursor pagination, `took_ms`;
  tsvector fallback when `pg_search` is unavailable.
- **Reconciliation:** `POST /api/v1/reconciliations` (pair; tolerant/fuzzy field comparison + line-item
  multiset matching), `POST /api/v1/reconciliations/auto` (spreadsheets ↔ invoices by invoice number
  or supplier+total), `GET /api/v1/reconciliations`; mismatches populate `CROSS_DOC_MISMATCH` findings
  on the source document via the validation registry.
- **Exports:** `POST /api/v1/export` JSON / streaming CSV / XLSX of filtered documents, records and
  findings.
- **Stats:** `GET /api/v1/stats/overview` (+ `/stats/timeseries`) with counts, queue depth, processing
  p50/p95, findings by rule/severity, top suppliers, daily volume; short-TTL Redis cache.
- **Jobs/DLQ:** `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/reprocess`,
  `POST /jobs/reprocess-failed` (new `reprocess` jobs; original failed job retained).
- **Document content + SSE:** `GET /documents/{id}/pages`, `GET /documents/{id}/text`,
  `GET /documents/{id}/pages/{n}/image` (cached PNG renders, DPI-capped; sheets 409),
  `GET /api/v1/events/stream` (Redis pub/sub SSE, document filter, heartbeat); nginx stream config.
- **Batches + OpenAPI:** upload `batch_name` creates/reuses a batch; routers tagged/described and
  `docs/openapi.json` exported; `.env.example`/compose wiring for embeddings/search/stats settings.
- **Tests/smoke:** 236 tests (+28): chunker/embeddings/RRF/cursors, canonical-field keyword
  search after correction, reranked pagination across the top-25 boundary, reconciliation pair/auto/
  tolerance/line-item, exports CSV/XLSX/JSON + formula neutralization, stats/cache, jobs retry/
  reprocess-failed, page image (PDF/image/sheet), SSE, batch sharing, OpenAPI freshness/contract.
  `scripts/smoke_search.sh` (clean compose, real fastembed mount, hybrid search + rerank, mini
  MRR/latency eval, reconciliation + source `CROSS_DOC_MISMATCH`, export, stats, failed-job reprocess);
  `eval/search_mini.json`, `scripts/search_eval_mini.py`, `scripts/export_openapi.py`.
- **Evidence:** `docs/evidence/p4/VERIFICATION.md`; gate `gate-20261222-231520.log` (3/3; 236 tests;
  MRR 1.0/1.0, warm p95 keyword 22.8 ms / semantic 30.2 ms / hybrid 63.0 ms); panel R1/R2/R3/Q3
  APPROVED after two review-fix rounds.

### Added (2026-12-22 — P3 extraction tiers, validation engine, corrections)
- **Local AI models** `scripts/setup_models.sh` (idempotent, models stay in `~/models/ledgerlens`):
  llama.cpp `b13604` CUDA 13.5 prebuilt `llama-server` + cudart (sha256 pinned), Qwen3-4B-Instruct-2507
  Q4_K_M GGUF (sha256 pinned, 2.5 GB), fastembed `google/embeddinggemma-300m` + `BAAI/bge-reranker-base`;
  `scripts/download_models.py`, `scripts/start_llm.sh` (start/stop, loopback bind, `-ngl 99 -c 4096
  -fa on --jinja -np 1`).
- **LLM layer** `ai/llm.py` (OpenAI-compatible provider, `response_format` json_schema strict, T=0,
  deadline-bounded timeouts/retries, health probe, in-process serialization, never raises),
  `ai/schema.py` (grammar schema + defensive canonicalization: type/format re-validation, caps,
  huge-number bounds), `ai/prompting.py` (untrusted-data fence + sanitization, line refs → block bbox
  mapping, token-budget chunking, evidence resolution), prompts `ai/prompts/extract_invoice.v1_*.md`.
- **Deterministic v1** (`pipeline/deterministic.py`): label variants, due date, tax id, section/explicit
  addresses, `@` line-item rows + optional tax %, receipt amount-only rows in source order,
  totals-in-words cross-check (incl. tens-cents phrases), `Sub Total` safety, evidence only on real blocks.
- **Fusion** `pipeline/fuse.py`: auto policy (OCR share, core coverage, line items, inconsistency,
  ambiguous doc type, `LL_EXTRACTION_MODE`), truth-table merge, strict evidence-support gate,
  source-preferring conflicts, LLM cache in `processed_cache` keyed `(sha256, prompt_version, model,
  chunk, prompt digest)`, deterministic fallback with `llm_fallback:*` warning.
- **Validation registry** `pipeline/validate.py`: all 18 §8 rules with spec severity/`blocks_auto_approval`,
  configurable thresholds, trigram + canonical-supplier duplicate helpers, `needs_review` derived
  strictly from open blocking findings.
- **Findings** `pipeline/findings.py` + `pipeline/validation_service.py`: identity-key diff semantics
  (keep open, keep manual-resolved/ignored, reopen auto-resolved, auto-resolve no-longer-firing, new
  key → new row), cross-document duplicate candidates, near-duplicate detail.
- **Schema** migration `7c1e2d3f4a5b`: `line_items`, `validation_findings.resolved_by`,
  `invoice_records.due_date`, `extraction_versions.raw_response_digest`, `ix_invoice_records_total`.
- **API**: `PATCH /api/v1/documents/{id}/extraction` (manual version + audit + revalidation),
  `POST …/revalidate`, `POST …/reprocess` (new `reprocess` job), `POST …/approve` (409 while
  blocking findings open), `GET …/history`, `POST …/findings/{fid}/resolve` (resolve/ignore + note);
  extraction payloads expose `raw_response_digest`.
- **Tests**: 208 total (+115): LLM provider/canonicalization (29), prompting (11), fusion (20),
  deterministic v1 (19), full rule registry (26), dedupe helpers (5), corrections API (17).
- **Smoke/scripts**: `scripts/smoke_extract.sh` (clean compose + host llama-server: digital→deterministic;
  correction round-trip; scanned→hybrid with `via=llm` bbox evidence + duplicate rule; live
  prompt-injection doc; latency log), `scripts/alembic_check.sh`; compose passes LLM env to the worker.

### Added (2026-12-22 — P2 ingestion & parsing)
- **Dependencies** (`apps/api`): `rapidocr` 3.10.1 (bundled PP-OCRv6 small ONNX models, offline),
  `onnxruntime`, `opencv-python-headless`, `pillow`, `openpyxl`, `xlrd`, `charset-normalizer`,
  `pdfplumber` (table fallback); dev `xlwt` for XLS fixture generation.
- **Unified content model** `pipeline/content.py` (`DocumentContent`/`PageContent`/`Block`/`Sheet`,
  backward-compatible `PdfContent` alias), `pipeline/pdf.py` (digital text + blocks + normalized
  bboxes, selective-OCR flag, encrypted/repaired/page-cap detection, capped-DPI PNG rendering,
  `find_tables` hook with pdfplumber fallback), `pipeline/text.py` kept as a compatibility shim.
- **OCR** `ai/ocr.py`: RapidOCR ONNX CPU adapter behind an injectable engine, preprocessing
  (width-based adaptive upscale, projection-profile deskew, conditional light denoise, blur/noise/
  DPI metrics), y-grouped gap-aware row reconstruction from OCR line boxes, per-page quality score,
  **page-parallel** spawn pool (4 workers × 2 threads, persistent per worker process) with
  per-page/doc timeouts and pool termination on timeout, page-hash cache in `processed_cache`.
- **Images** `pipeline/images.py`: JPG/PNG/TIFF (multi-frame), EXIF orientation, alpha flattening,
  pixel-bomb and frame caps (`IMAGE_TOO_LARGE`), corrupt-image mapping (`CORRUPT_FILE`).
- **Spreadsheets** `pipeline/tabular.py`: XLSX (openpyxl read-only/data-only, ZIP expansion/ratio
  guard, merged cells from worksheet XML, formula-without-cached-value warnings, formulas never
  executed), XLS (xlrd, date cells), CSV (BOM/encoding detection, delimiter sniffing, row/cell
  caps); layout detection: flat one-row-per-invoice tables (multi-record) and key/value header +
  line-item table; synonym maps → canonical fields with `{source: spreadsheet, sheet, cell}`
  evidence; strict no-invented-values semantics.
- **Classification v0** `pipeline/classify.py`: `invoice | receipt | spreadsheet_invoice | other |
  unknown` (strong invoice signals override weak "invoice" mentions in non-invoice documents).
- **Orchestration** `pipeline/ingest.py` + `tasks.py`: format dispatch, selective PDF OCR, sheet
  persistence, multi-record extraction (`extraction_versions` per record with sequential versions;
  document detail adds `records[]` with record 0 mirrored top-level), OCR cache adapter with
  `ON CONFLICT DO NOTHING`, deadline/TIMEOUT handling.
- **Schema** migration `85f5e84277fc`: `document_pages` (unified pages incl. `source="sheet"` rows
  with row/cell blocks), `processed_cache`, and `documents.{sheet_count, ocr_pages, quality_score,
  metadata}`.
- **API**: upload accepts `.pdf/.jpg/.jpeg/.png/.tif/.tiff/.xlsx/.xls/.csv` with extension
  allowlist + magic-byte checks (415 `UNSUPPORTED_TYPE`/`MAGIC_MISMATCH`, 422 `EMPTY_FILE`, 413
  `FILE_TOO_LARGE`); summary exposes page/sheet/OCR/quality fields; detail exposes `records[]`.
- **Error taxonomy**: `UNSUPPORTED_TYPE`, `FILE_TOO_LARGE` (size or PDF page cap), `EMPTY_FILE`,
  `CORRUPT_FILE`, `ENCRYPTED_PDF`, `UNREADABLE_PDF` (incl. repaired/truncated PDFs),
  `IMAGE_TOO_LARGE`, `UNSUPPORTED_ENCODING`, `SHEET_LIMIT`, `NO_TEXT_FOUND`, `TIMEOUT`; all caps
  configurable via `LL_*` env (documented in `.env.example`).
- **Fixtures** `scripts/gen_fixtures.py`: sample/incomplete/multi-page PDFs, scanned PDF/PNG/JPG,
  2-frame TIFF, EXIF-rotated JPG, 2-sheet XLSX (merged note), XLS, flat CSV, key-value+table CSV;
  hostile corpus: truncated/encrypted PDFs, corrupt XLSX/XLS/PNG, image bomb, zip bomb,
  1001-page PDF, blank XLSX/PNG, undecodable CSV.
- **Web (minimal)**: upload input accepts all supported formats; detail shows sheet/OCR/quality
  metadata and multi-record indicator; `scripts/screenshot-p2.mjs` captures three P2 screenshots.
- **Scripts/evidence**: `scripts/smoke_formats.sh` (clean compose + full format matrix + hostile
  corpus + boundary checks + duplicates), `scripts/bench_ingest.py` (OCR pages/s + 1,000-page
  digital parse), `docs/evidence/p2/VERIFICATION.md`.
- **Datasets** (`eval/datasets/build.py`, stdlib only; `eval/datasets/README.md`;
  `eval/manifest.json`): bounded deterministic subsets of CORD-v2 (100), SROIE (100),
  InvoiceOCR-Synth (100), ConfBench (25 originals + 2 degradation variants = 75 PDFs; CC-BY-NC
  eval-only) downloaded via HF datasets-server rows API / resolve URLs into gitignored `eval/data/`
  with checksums, licenses and GT field-coverage inspection (`--subset all --inspect`, idempotent).
- **Tests**: 93 backend tests now pass (65 new): OCR preprocessing/real degraded OCR/parallel
  pool/cache/timeout watchdog; PDF multi-page/selective OCR/page cap/encrypted/truncated/render/
  table hooks/progress; images incl. EXIF/TIFF per-frame & aggregate caps; tabular layouts/
  evidence/formula warning/BOM/EU decimals/caps/merged-cell caps/hostile/deadline; classification;
  dedupe hashing + fuzzy keys; format-matrix end-to-end through the API incl. hostile corpus,
  duplicates, multi-record, near-duplicate flag, long fields/names, orphan-blob avoidance, per-page
  progress, timeout and worker-survival checks. ruff + mypy clean.
- **P2 review hardening (commit `dc234af`)**: FR-1.7 near-duplicate flag
  (`documents.is_near_duplicate`, migration `dfdf907311e1`; perceptual dHash + fuzzy invoice key),
  FR-1.4 per-page progress events, enforced single-page OCR timeout (watchdog) + pool batch budget,
  parse-loop deadlines, evidence `source` (`ocr` vs `text_layer`), earliest-anchor sheet layout
  detection, EU decimal parsing, per-frame image caps, streamed/capped merged-cell handling,
  generic API error messages, two-phase upload validation (no orphan blobs), versioned/DPI-aware
  OCR cache key, short-text-layer preservation when OCR returns empty; round-2 fix bounds
  cumulative merged-cell work + deadline and resets the OCR engine after a watchdog timeout.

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
