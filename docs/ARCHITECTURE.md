# Architecture — LedgerLens

Owner: docs-writer · Status: P8 final delivery · Scope: how the system is put together and why.
Sources of truth: the code under `apps/`, the spec (`docs/specs/001-ledgerlens.md` §5, §6, §9, §10, §11),
the ADRs under `docs/adr/`, and measured results in `docs/BENCHMARKS.md` / `docs/EVALUATION.md`.
Diagrams are committed as Graphviz sources next to their renders:

| Diagram | Render | Source |
|---|---|---|
| System components | [architecture.png](assets/architecture.png) · [architecture.svg](assets/architecture.svg) | [`assets/architecture.dot`](assets/architecture.dot) |
| Document + search pipeline | [architecture-pipeline.png](assets/architecture-pipeline.png) · [architecture-pipeline.svg](assets/architecture-pipeline.svg) | [`assets/architecture-pipeline.dot`](assets/architecture-pipeline.dot) |

Regenerate from `docs/assets/` with `dot -Tsvg <name>.dot -o <name>.svg` and
`dot -Tpng -Gdpi=140 <name>.dot -o <name>.png` (Graphviz 16.1.3 was used for the committed renders).

## 1. Context and goals

LedgerLens turns PDFs, scans/images, spreadsheets and CSVs into validated, searchable, auditable
invoice data. It is **local-first**: a single-host Docker Compose stack runs the API, workers,
PostgreSQL and Redis, and the open-weight models either run in-process (OCR, embeddings, reranker)
or on a host-native `llama-server`. No cloud API keys are required; after the one-time model
download (`scripts/setup_models.sh`) the pipeline works offline (ADR-0002). The default deployment
is a **single workspace** on `127.0.0.1` — every authenticated user can see every document
(`docs/SECURITY.md` §Residual risks); multi-tenancy is not built.

The extraction design is **deterministic-first**: a regex/label/table deterministic tier always runs,
and a local Qwen3-4B tier (llama.cpp, strict JSON schema, `temperature=0`) may only fill or challenge
fields when the auto policy triggers. LLM values must cite a document line whose text supports the
typed value (evidence gate), and an LLM failure never erases deterministic values or fails the
document — it is recorded as an `llm_fallback:<error>` warning. Background work runs on Celery with
Redis as broker; one PostgreSQL image (ParadeDB) provides relational storage, BM25 keyword search,
pgvector semantic search and trigram fuzzy matching. The React SPA has a live mode and a static
snapshot mode for the public demo. Decisions and alternatives are recorded in
[ADR-0001](adr/0001-stack-and-architecture.md) (stack), [ADR-0002](adr/0002-local-ai-models.md)
(local AI), [ADR-0003](adr/0003-search-storage.md) (search/storage), and
[ADR-0004](adr/0004-frontend-demo.md) (frontend/demo); [ADR-0005](adr/0005-evaluation-datasets.md)
covers evaluation data.

## 2. System components

![LedgerLens system architecture](assets/architecture.png)

*Rendered from the committed source [`docs/assets/architecture.dot`](assets/architecture.dot); vector
version: [`docs/assets/architecture.svg`](assets/architecture.svg).*

| Component | Runs as | Responsibility (code evidence) |
|---|---|---|
| Browser SPA | `apps/web` (Vite 6, React 18, TypeScript strict, TanStack Query, React Router, Recharts, `pdfjs-dist`) | Upload, documents, review, correction, search, reconcile, jobs, settings; PDF.js canvas viewer with a percentage-based evidence overlay (`src/pages/document-detail/SourceViewer.tsx`, `EvidenceOverlay.tsx`). `VITE_DEMO=true` builds a static demo that reads `public/demo/` (`src/demo/`) and never calls the API. Tokens live in `localStorage["ledgerlens.auth.v1"]` (`docs/SECURITY.md`). |
| nginx edge | `web` service, `deploy/nginx.conf`, `:80` → host `127.0.0.1:8088` | Serves the built SPA, sets CSP + `nosniff` / `X-Frame-Options: DENY` / `Referrer-Policy`, proxies `/api/`, `/health`, `/ready` to `api:8000`, disables buffering for `/api/v1/events/stream`, caps bodies at 110 MB with a JSON `FILE_TOO_LARGE` envelope. |
| FastAPI API | `api` service, `uvicorn ledgerlens.main:app` on `:8000` (host `127.0.0.1:8000`) | App factory and middleware in `ledgerlens/main.py` (`create_app`); sync SQLAlchemy 2 + psycopg3 in the threadpool, SSE async. Routers: `auth`, `tokens`, `admin`, `documents`, `content`, `extraction`, `search`, `reconciliations`, `exports`, `stats`, `jobs`, `events` (SSE), `health` (`/health`, `/ready`, `/api/v1/system/info`, `/metrics`). Shared `{error:{code,message,details,request_id}}` envelope. |
| Celery `worker` | `celery -A ledgerlens.pipeline.tasks.celery_app worker --concurrency=2 -Q doc` | Consumes `doc`. Runs `ledgerlens.process_document` (parse → extract → validate → index → finalize) and the beat-registered recovery/GC tasks when scheduled. |
| Celery `worker-llm` | same image, `--concurrency=1 -Q llm` | Runs `ledgerlens.llm_complete` (`ai/llm_tasks.py`): the only process that calls llama-server when `LL_LLM_QUEUE_ENABLED=true` (compose default). A single in-flight GPU/CPU slot. |
| Celery `worker-beat` | `celery ... beat`, schedule in `celery_app.py` | Fires `ledgerlens.recover_stale_claims` every `LL_RECOVERY_INTERVAL_S` (60 s) and `ledgerlens.gc_orphan_blobs` every `max(recovery_interval_s, 300)` s. |
| PostgreSQL | `db` service, `paradedb/paradedb:0.28.3-pg19`, host `127.0.0.1:5433`, volume `pgdata:/var/lib/postgresql` | One image carries PostgreSQL 19 + `pg_search` 0.28.3 (BM25) + `pgvector` 0.8.7 + `pg_trgm`. All relational, JSONB, lexical and vector data live here (ADR-0003). |
| Redis | `redis` service, `redis:7-alpine`, host `127.0.0.1:6380` | Celery broker and result backend, SSE pub/sub, rate-limit sorted sets, short-TTL stats cache, refresh/access-token revocation. Ephemeral by design; see §4 and `docs/SECURITY.md`. |
| Blob storage | Docker volume `blobs:/data/blobs` (`LL_STORAGE_DIR`), mounted in `api`, `worker`, `worker-llm`, `worker-beat` | Content-addressed source files `blobs/<sha[:2]>/<sha256>.<ext>`, `tmp/*.part` staging, `renders/` page-image cache (`ledgerlens/storage.py`, `api/routes/content.py`). |
| llama.cpp server | Host-native `llama-server` on `127.0.0.1:8081` (`scripts/start_llm.sh`), reached from containers via `host.docker.internal:8081` | Qwen3-4B-Instruct-2507 Q4_K_M with `-ngl 99 -c 4096 -fa on --jinja -np 1`; OpenAI-compatible `/v1/chat/completions` with `response_format: json_schema`. Not a compose service: the optional `llm` profile mentioned in ADR-0002 is not defined in `deploy/docker-compose.yml`, so the host-native server is the only wired path. |
| fastembed models | Python library inside the `api` and `worker` processes (ONNX) | `google/embeddinggemma-300m` (768-d chunk/query embeddings) and `BAAI/bge-reranker-base` (optional top-25 cross-encoder). Compose sets `LL_EMBEDDINGS_CACHE_DIR=/models/fastembed` but mounts no model volume there; when the cache is absent the provider reports `is_fallback` and uses the deterministic hash embedder / lexical reranker (`ai/embeddings.py`). |

The compose file exposes only host loopback ports (5433, 6380, 8000, 8088) and uses no TLS; that is
the documented local-usage profile (`docs/SECURITY.md`).

## 3. Request and document pipeline

![LedgerLens document and search pipeline](assets/architecture-pipeline.png)

*Rendered from [`docs/assets/architecture-pipeline.dot`](assets/architecture-pipeline.dot); vector
version: [`docs/assets/architecture-pipeline.svg`](assets/architecture-pipeline.svg).*

### 3.1 Upload — a fast two-phase request

`POST /api/v1/documents` (`api/routes/documents.py`) does **no parsing, OCR or extraction**:

1. **Phase 1** validates every filename/extension (allowlist via `EXTENSION_FORMAT`) and the
   request-level limits (`max_files_per_request` 50, `batch_name` ≤ 255 chars) before any side effect.
2. **Phase 2** stages every file to `tmp/<uuid>.part` while hashing it (`BlobStore.stage`, 100 MB
   per-file default), rejects empty files, and checks magic bytes against the extension. If any file
   fails, the request fails and no blob or row is committed.
3. **Phase 3** takes a transaction-scoped advisory lock (`pg_advisory_xact_lock`, key
   `BLOB_GC_LOCK_KEY = 817263541`) that serializes it with orphan-blob GC, dedupes by SHA-256,
   commits each blob (`blobs/<sha[:2]>/<sha256>.<ext>`, refreshing mtime on reuse), creates
   `Document(status=queued)` and `Job(type=process)` in one transaction, and — after the commit —
   calls `process_document.delay(id)`. Response: `202` with per-file document/duplicate entries.
   A broker failure at enqueue time is logged and leaves the document `queued`.

### 3.2 Worker pipeline stages

A delivery claims the document atomically
(`UPDATE documents ... WHERE status='queued' RETURNING id`); a redelivered message finds nothing to
claim and returns. `Document.stage` and `progress` then move through:

| Stage (`Document.stage`) | Progress | What happens |
|---|---|---|
| `queued` | 0 | Row written by the upload; `Job(status=queued, attempt=1, max_attempts=3)`. |
| `extracting_text` | 5 → 49 | `parse_document` (`pipeline/ingest.py`): PDF text layer + blocks via PyMuPDF (`pipeline/pdf.py`); OCR only pages flagged `needs_ocr` via RapidOCR; image files OCR directly; CSV/XLSX/XLS become sheet pages (`pipeline/tabular.py`). Progress is reported per page for text, OCR and sheets, throttled to bucket changes. |
| `extracting_fields` | 50 | `extract_document`: spreadsheets are fully deterministic and stop here. PDFs/images run `extract_invoice_deterministic`, classify the document type, then `fuse_extraction`. In `auto` mode the LLM tier runs when OCR covers ≥ 50 % of pages, fewer than 4 of 5 core fields are present, line items are missing or arithmetically inconsistent, or `doc_type` is unknown; `always`/`never` override the policy. |
| `validating` | 80 | Near-duplicate detection, then the rule registry (`pipeline/validate.py`); `sync_findings` writes `validation_findings`; one `ExtractionVersion` per invoice record (immutable, `is_current`) plus normalized `invoice_records` and `line_items`; `refresh_document_search_text` regenerates `metadata.search_text`. |
| `indexing` | 90 | `index_document`: page-aligned chunks (400 tokens, 60 overlap), cached embeddings in `processed_cache`, existing chunk rows reused when content and `embedding_model` are unchanged, `document_chunks` replaced. |
| `done` | 100 | `Document.status=completed`, `doc_type`, `processing_ms`; `recompute_review_state` sets `needs_review`; job `succeeded`; `document.completed` event. |

Every transition writes a `document_events` row and publishes a Redis event that
`GET /api/v1/events/stream` forwards as SSE (`api/routes/events.py`; the nginx location disables
buffering). Failures end as a structured `failed` document and job with an error code
(`PipelineError.code`, `TIMEOUT`, `STALE_CLAIM`, or the generic `INTERNAL_ERROR`).

### 3.3 Search path (`GET /api/v1/search`)

- **Keyword leg** (`mode=keyword|hybrid`, `pipeline/search.py`): `pg_search` BM25 over
  `document_chunks.content` (`|||`/`pdb.score`, up to 500 candidates per leg). If `pg_search` fails it
  falls back to `tsvector` + `ts_rank_cd` and reports `lexical_backend`/`degraded`. A second,
  document-level leg searches `documents.search_vector` (`ts_rank_cd`) and is merged in for documents
  that the chunk search did not match — this is how a manually corrected canonical field is findable
  even when it never appears in page text.
- **Semantic leg**: query embedding (fastembed, or hash fallback) against `document_chunks.embedding`
  with pgvector cosine distance, filtered to the query's `embedding_model`; `SET LOCAL hnsw.ef_search`
  is applied per request (64 default, configurable).
- **Hybrid**: Reciprocal Rank Fusion (`k=60`) over the two document-level ranked lists. Rerank is
  opt-in (`rerank=false` by default): `bge-reranker-base` scores the top 25 and the list is re-sorted
  by rerank score.
- **Filters** (doc_type, status, needs_review, supplier, currency, invoice date range, total range,
  created range, batch, validation rule, has_findings) are SQL conditions applied to both legs before
  ranking. Results carry `score_breakdown {bm25, vector, rrf, rerank}`, snippet, page and chunk index.
- **Pagination**: score keyset cursor (`{s, d}`) for non-reranked lists; a position cursor for
  reranked lists because the score scales differ. Both are bound to query/mode/rerank/filters and
  return `422 INVALID_CURSOR` on mismatch. The page size defaults to 20 (max 100).

### 3.4 Corrections, reprocess, reconciliation, export

- `PATCH /api/v1/documents/{id}/extraction` writes a new immutable version (`origin=manual`),
  re-validates, and keeps the previous versions in history. `POST .../revalidate` recomputes findings
  without a new version; `POST .../approve` records review state; findings are resolved with
  `POST .../findings/{fid}/resolve`.
- `POST /api/v1/documents/{id}/reprocess` returns `409 ALREADY_PROCESSING` while the document is
  `queued` or `processing`; otherwise it creates a `Job(type=reprocess)` and re-enqueues on the `doc`
  queue. `POST /api/v1/jobs/reprocess-failed` does the same for failed jobs.
- `POST /api/v1/reconciliations` (pair) and `POST /api/v1/reconciliations/auto` (record matching)
  run **synchronously in the API request**: they compare canonical fields and line items, store a
  `reconciliations` row, and re-validate the source document. Correcting a document does not
  recompute existing reconciliation rows until the endpoint is called again.
- `POST /api/v1/export` builds a filtered CSV/XLSX/JSON export synchronously from the current
  extraction versions; spreadsheet cells are neutralized against formula injection
  (`api/routes/exports.py`).

## 4. Data and storage topology

`docs/SCHEMA.md` is the companion schema reference (ER diagram, column dictionary, index rationale);
`docs/specs/001-ledgerlens.md` §6 is the original design table. The 14 tables in
`ledgerlens/models.py`:

| Group | Tables | Purpose |
|---|---|---|
| Identity & audit | `users`, `api_tokens`, `batches`, `document_events` | Argon2id users, hashed API tokens with scopes, upload batches, append-only audit trail (`actor`, `event_type`, `detail`). |
| Documents & pages | `documents`, `document_pages`, `processed_cache` | Source metadata, dedupe `sha256` (unique), status/stage/progress, type/review flags, `metadata` JSONB, generated `search_vector`; unified page/sheet rows (`source` = `text_layer|ocr|sheet`, `blocks` JSONB, `quality` JSONB, `mean_conf`); stage-result cache (OCR by page-image hash, embeddings, LLM responses). |
| Jobs | `jobs` | One row per process/reprocess request: `attempt`, `max_attempts`, queue, worker, timestamps, error. |
| Extraction | `extraction_versions`, `invoice_records`, `line_items` | Immutable envelopes (data, confidence, evidence, warnings, provider/model/prompt version) with a current-version pointer; normalized records and line items for filters, validation and reconciliation (`numeric(18,2)` money). |
| Validation & reconciliation | `validation_findings`, `reconciliations` | Rule code/severity/field/message/status; reconciliation status/score/field and line-item results. |
| Search | `document_chunks` | `(document_id, chunk_index)` unique; content, `token_count`, `embedding vector(768)` + `embedding_model`, generated `tsv`. |

- **Indexing**: `document_chunks.embedding` has an HNSW index (`vector_cosine_ops`, `m=16`,
  `ef_construction=64`), `tsv` and `documents.search_vector` have GIN indexes, `invoice_records`
  carries btree indexes on supplier/invoice number/date/total/currency plus `pg_trgm` GIN indexes on
  `supplier_name_norm` and `invoice_number_norm` for fuzzy duplicate lookup. BM25 is provided by
  `CREATE INDEX ix_document_chunks_content_bm25 ON document_chunks USING paradedb (id, content)`,
  created by the migration only when the `pg_search` extension is present; keyword search also reads
  the generated `documents.search_vector` (`to_tsvector('simple', metadata->>'search_text')`).
- **Migrations**: Alembic from day one; five revisions under `apps/api/migrations/versions`
  (init skeleton → ingestion/parsing pages + cache → near-duplicate flag → line-item/finding
  adjustments → Plan 4 search/reconcile; see [`docs/SCHEMA.md`](SCHEMA.md) for the linear chain).
  The `api` container runs `alembic upgrade head` before uvicorn; `scripts/alembic_check.sh` guards
  model/migration drift.
- **Embeddings**: dimension is fixed at 768 in the column (`Vector(768)`) and in
  `LL_EMBEDDINGS_DIM`; rows are matched on `embedding_model`, so switching models requires new
  vectors (re-embedding guidance is in `docs/EVALUATION.md`) and an ALTER if the dimension changes.
- **Redis**: Celery queues and results, `EVENT_CHANNEL` pub/sub for SSE, rate-limit sorted sets per
  identity/bucket, stats cache (`LL_STATS_CACHE_TTL_S=30`), and consume-once refresh-token `jti`
  markers (`docs/SECURITY.md`). Redis is treated as best-effort: API reads fall back to Postgres,
  SSE publish no-ops, the rate limiter fails open, and revocation degrades to JWT expiry.
- **Blobs**: content-addressed local volume behind `ledgerlens/storage.py` (`BlobStore`);
  `resolve()` rejects paths escaping the storage root; page-image renders are cached under
  `renders/` by SHA-256 and DPI. There is no S3/object-store backend.

## 5. Reliability and failure handling

All limits are `LL_`-prefixed settings in `ledgerlens/config.py`.

| Concern | Behaviour | Evidence |
|---|---|---|
| Delivery & duplicate safety | `acks_late`, `reject_on_worker_lost`, `worker_prefetch_multiplier=1`, worker/task events on; broker `visibility_timeout = document_timeout_s + 300`; the atomic `queued → processing` claim makes overlapping deliveries no-ops. | `celery_app.py` |
| Time budgets | Soft limit `document_timeout_s` (600 s) → `SoftTimeLimitExceeded` becomes a `TIMEOUT` failure; hard limit `max(task_hard_time_limit_s=660, soft+60)`; the same deadline is passed into parsing, OCR, extraction and indexing, plus per-OCR-page timeout 60 s. | `celery_app.py`, `pipeline/tasks.py`, `ai/ocr.py` |
| Retries | Only `sqlalchemy.exc.OperationalError` is treated as transient: while `job.attempt < job.max_attempts` (default 3) the job is re-queued, `attempt` incremented, and `self.retry` is called with exponential backoff capped at 30 s plus positive jitter (`compute_retry_delay`). Other pipeline errors fail terminally; unexpected exceptions become `INTERNAL_ERROR` with a generic message (the traceback goes to logs only). | `pipeline/tasks.py` |
| Stale claims | `worker-beat` runs `recover_stale_claims` every 60 s; documents still `processing` with `updated_at` older than `stale_claim_timeout_s` (900 s) are selected `FOR UPDATE SKIP LOCKED` and re-queued while `job.attempt < max_attempts`, else failed with `STALE_CLAIM`. Re-enqueue happens after commit; a broker outage leaves the row `queued`. | `pipeline/recovery.py` |
| Orphan blobs | `gc_orphan_blobs` (every ≥ 300 s) takes the same transaction advisory lock as uploads, deletes unreferenced blobs older than `orphan_grace_s` (3600 s) and stale `*.part` files; blob reuse refreshes mtime. | `pipeline/recovery.py`, `routes/documents.py` |
| LLM tier isolation | With `LL_LLM_QUEUE_ENABLED=true` the doc worker sends `llm_complete` to the `llm` queue and waits on `AsyncResult.get(timeout=budget+1.0)` inside `allow_join_result()`, with the budget clamped to the remaining document deadline. Any dispatch/wait error returns `LlmResult(ok=False, error="llm_queue_unavailable:…")`; `fuse_extraction` keeps the deterministic envelope and appends `llm_fallback:<error>`. llama-server itself runs a single slot (`-np 1`) and the local HTTP path serializes on a process lock. | `ai/llm.py`, `ai/llm_tasks.py`, `pipeline/fuse.py` |
| OCR degradation | OCR uses a process pool (4 workers × 2 threads by default) only when available; Celery prefork children are daemonic and cannot spawn that pool, so the worker falls back to an in-process daemon-thread watchdog per page. A hung call resets the engine singleton; a timed-out pool is shut down and the document fails with `TIMEOUT`. OCR results are cached by page-image hash; an empty OCR result on a page that still has a short text layer keeps the text layer (`ocr_empty`). | `ai/ocr.py`, `pipeline/ingest.py` |
| Search degradation | Missing `pg_search`, a failing embedding provider, or a reranker error sets `degraded=true` and/or falls back to tsvector/lexical scoring instead of failing the request. | `pipeline/search.py`, `routes/search.py` |
| API boundaries | A request-id middleware wraps every request, converts unhandled exceptions to the JSON envelope, and defaults `Cache-Control: no-store`; DB pool is bounded (`pool 10 + overflow 20`, pool timeout 30 s) with a 15 s per-connection `statement_timeout`. | `main.py`, `db.py` |

## 6. Security boundaries

Full controls, residual risks and verification commands are in [`docs/SECURITY.md`](SECURITY.md); the
short version by boundary:

| Boundary | Controls |
|---|---|
| Browser → nginx | Strict CSP, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`; 110 MB body cap; SPA assets immutable-cached (headers repeated on the asset location). |
| nginx → API | API listens on `127.0.0.1:8000` in compose; CORS restricted to `LL_CORS_ORIGINS`; API adds the same security headers plus `X-Request-Id` and `no-store`. |
| Caller → API | Auth **on by default** (`LL_AUTH_DISABLED=false`): HS256 JWT access 15 min (`type=access`, `jti`), refresh 7 days with single-use atomic rotation (`SET NX`), logout revokes both `jti`s in Redis; `/docs`, `/redoc`, `/openapi.json` are gated. API tokens are `ll_<prefix>_<secret>` stored only as SHA-256 + prefix, shown once, scoped `read`/`write` (enforced per HTTP method), cannot manage tokens; passwords are Argon2id. `/api/v1/admin/stats` requires the `admin` role. |
| Rate limiting | Redis sliding window: 120/min default per token digest (or IP), 20/min upload, 10/min login keyed by trusted client IP only; `429 RATE_LIMITED` with `Retry-After`; fails open if Redis is down. |
| Upload surface | Extension allowlist + MIME map + magic-byte check, empty-file rejection, 100 MB/file and 50 files/request caps, two-phase commit; PDF page cap (1000) and encrypted-PDF rejection; image pixel/frame caps; XLSX/CSV sheet, row, column, cell, zip-entry and compression-ratio caps with formulas read as data only; sanitized display basename never used as a path. |
| Document content vs the LLM | Content is placed inside `<<<UNTRUSTED_DOCUMENT>>>` fences; `sanitize_untrusted` also redacts instruction-like lines (a heuristic line filter, not a formal guarantee); output is constrained to a strict JSON schema and re-validated, then each non-null LLM value must pass the evidence gate. Deterministic values are never erased by the LLM. |
| Logs & metrics | JSON logs pass a redaction processor (Authorization/secret/password keys, `Bearer …`, `ll_…_…` tokens); request logs omit bodies, text and query strings. `/metrics` requires `LL_METRICS_TOKEN` when set, otherwise an authenticated principal. Audit rows live in `document_events`. |

## 7. Performance and scaling

Measurements below are copied from [`docs/BENCHMARKS.md`](BENCHMARKS.md) (run 2026-12-23, 16 logical
CPUs, `scripts/bench.sh`); the benchmark compose override runs with extraction disabled, hash
embeddings, lexical reranker and the stats cache off — it measures the plumbing, not LLM quality.

| Measurement | Measured |
|---|---|
| Upload acknowledgement p95 | 15.84 ms (p50 10.86 ms) |
| 1,000-page digital PDF, API end-to-end | 3.12 s median (range 2.91–3.14 s; worker `processing_ms` 2845) |
| 200-doc mixed batch (100 CSV + 100 one-page PDFs) | 15.62 s, 12.8 docs/s, 0 failed |
| API GET `/documents` / `/documents/{id}` p95 | 44.88 ms / 49.32 ms |
| API GET `/stats/overview` p95 | 97.05 ms (cache TTL 0 in the bench) |
| Search p95 — keyword / semantic / hybrid | 130.86 ms / 58.16 ms / 82.56 ms (hybrid, no rerank) |
| OCR warm throughput | 2.137 pages/s (8 scanned pages, 4 workers × 2 threads; range 2.114–2.148); cold pool 1.602 pages/s |
| In-process pipeline peak RSS | 634.5 MB (`scripts/bench_ingest.py`, includes RapidOCR/PyMuPDF/ONNX) |

Search quality on the committed query set (`docs/EVALUATION.md`): MRR / nDCG@10 of 0.9350 / 0.9189
(keyword), 0.7806 / 0.7086 (semantic), 0.8840 / 0.7989 (hybrid) and 0.9167 / 0.8774 (hybrid with
rerank). Rerank buys ~+0.08 nDCG@10 but with a warm CPU p95 of 1385.53 ms versus 54.76 ms for hybrid
— therefore `rerank` defaults to off and the API benchmark keeps rerank off for its < 300 ms target.

**Scaling notes that follow from the architecture**

- **API** is stateless apart from Redis-backed ephemeral state (rate limits, revocation, stats
  cache), so replicas can sit behind a proxy; each open SSE stream holds an async Redis pub/sub
  subscription, and Redis loss is tolerated but degrades those features (`docs/SECURITY.md`).
- **Workers** scale horizontally on the `doc` queue; the `llm` queue is deliberately pinned to
  concurrency 1 because the host llama-server exposes a single slot (`-np 1`). OCR runs 4 worker
  processes × 2 threads per worker by default and the in-process pipeline peaked at 634.5 MB RSS,
  which is the memory sizing bound per worker; timings vary with host load (2.86–3.12 s for the
  1,000-page run and 5.49–15.62 s for the 200-doc batch across committed runs).
- **PostgreSQL** is the single primary: one ParadeDB image holds relational, BM25 and HNSW data, so
  search and writes share a database whose indexes are bounded by the candidate cap (500 per leg)
  and a 15 s statement timeout. There is no read replica or sharding.
- **LLM capacity** is one request at a time; when the queue is disabled, the doc worker calls
  llama-server directly and only the in-process lock serializes calls, so worker concurrency 2 can
  queue behind one server slot. With the queue enabled, a document worker waits at most the
  remaining document budget and then falls back deterministically.
- **GPU vs CPU**: llama-server uses `-ngl 99` (CUDA build) when the GPU is available; embeddings and
  the reranker are ONNX on CPU. The benchmark run did not use the GPU; the CUDA build was chosen
  because a 4B Q4 model fits the 4 GB VRAM reference GPU (ADR-0002, `docs/BENCHMARKS.md`).

**Deliberately not built**: multi-tenant or per-workspace row-level access control (single workspace
by design), hosted autoscaling/high availability, TLS termination, object-store blob backend,
distributed or multi-GPU LLM serving. The hybrid evaluation sample is 180 documents and the
deterministic evaluation sample is 555 (plus 5 expected hostile rejections); public-dataset
extraction accuracy remains low and is reported honestly in `docs/EVALUATION.md`.

## 8. Design decisions and trade-offs

| Decision | Alternatives considered | Consequence / trade-off | ADR |
|---|---|---|---|
| Monorepo: FastAPI + Celery/Redis + PostgreSQL (ParadeDB) + Vite React, sync SQLAlchemy in the threadpool | NestJS + BullMQ + Python OCR sidecar; ARQ/Dramatiq; SQLite + sqlite-vec; MinIO | One language for API and ML; Celery retry/visibility semantics out of the box; two datastores' worth of features in one image; acknowledged cost: Celery boilerplate and the pinned `paradedb:0.28.3-pg19` image. | [0001](adr/0001-stack-and-architecture.md) |
| Local AI only: RapidOCR ONNX, Qwen3-4B via llama.cpp, fastembed embeddings/reranker, behind provider interfaces with deterministic/hash/lexical fallbacks | Tesseract, Docling, Ollama, larger 7–8B models, cloud APIs | Fully offline, no keys; the 4B model's accuracy on noisy OCR is the weakest assumption (measured in `docs/EVALUATION.md`); embedding dim tied to the model. | [0002](adr/0002-local-ai-models.md) |
| Deterministic-first fusion with JSON-schema LLM output and an evidence gate | LLM-first extraction; free-text JSON parsing | Deterministic values always present; LLM only fills/validates; hallucination measured 0 on the eval sets; OCR-heavy docs trigger the LLM more often. | [0002](adr/0002-local-ai-models.md) |
| One Postgres for relational + BM25 (`pg_search`) + pgvector HNSW + pg_trgm; RRF hybrid; rerank opt-in | Plain pgvector + tsvector; Qdrant/Weaviate; sqlite-vec | No second datastore; fallback to tsvector needs only the lexical SQL path; image availability/pinning is a dependency; rerank stays off by default because of CPU latency. | [0003](adr/0003-search-storage.md) |
| Vite SPA with a static `VITE_DEMO=true` snapshot for the public demo | Next.js SSR; hosted backend | Demo is free to host on GitHub Pages and generated from real backend output; two data paths (live API + snapshot) need discipline; no live infrastructure for the public link. | [0004](adr/0004-frontend-demo.md) |
| Evaluation on public corpora (CORD-v2, SROIE, InvoiceOCR-Synth, ConfBench eval-only) plus a project-owned synthetic paired suite | DocILE (token-gated), FUNSD/Kleister (no invoice fields), public paired PDF+XLSX corpus (none exists) | Reproducible numbers with licenses recorded; fields absent from a dataset's GT are excluded from its denominators; raw data not redistributed. | [0005](adr/0005-evaluation-datasets.md) |

Reproduce the checks: `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh" "bash scripts/e2e.sh" "bash scripts/bench.sh" "bash scripts/alembic_check.sh"`
(the gate helper is documented in `docs/TESTING.md` and `docs/SECURITY.md`).

## 9. Repository map

| Path | Contents |
|---|---|
| `apps/api/ledgerlens/` | `main.py` (app factory, middleware, error envelope), `api/routes/` (13 route modules), `pipeline/` (tasks, ingest, pdf, tabular, ocr, deterministic, fuse, validate, indexing, search, reconcile, recovery), `ai/` (llm, llm_tasks, embeddings, ocr, prompting, schema, prompts), `security/` (auth, tokens, passwords, seed), `observability/`, `models.py`, `schemas.py`, `config.py`, `celery_app.py`, `storage.py`, `cache.py`, `rate_limit.py`. |
| `apps/api/migrations/` | Alembic environment + five revisions; `apps/api/tests/` holds the 315-test suite (unit, pipeline with Postgres/Redis, API, security). |
| `apps/web/` | Vite + React + TS SPA (`src/pages/*`), demo snapshot client (`src/demo/`), Vitest tests and Playwright specs (`e2e/live.spec.ts`, `e2e/demo.spec.ts`). |
| `deploy/` | `docker-compose.yml`, `Dockerfile.api`, `Dockerfile.web`, `nginx.conf`, `.env.example`. |
| `eval/` | Dataset builders/adapters, synthetic generator, harness and committed summary reports. |
| `scripts/` | `setup_models.sh`, `start_llm.sh`, `bench.sh`, `e2e.sh`, `smoke*.sh`, `build_demo.sh`, `alembic_check.sh`, `gates/task-gate.sh`, `lib/ensure_env.sh`. |
| `docs/` | Spec, ADRs, plans, `SECURITY.md`, `BENCHMARKS.md`, `EVALUATION.md`, `TESTING.md`, this file, `openapi.json`, evidence per plan under `evidence/`. |

Related documents: [spec §5–§11](specs/001-ledgerlens.md) · [schema reference](SCHEMA.md) ·
[pipeline details](PIPELINES.md) · [security](SECURITY.md) · [benchmarks](BENCHMARKS.md) ·
[evaluation](EVALUATION.md) · [testing](TESTING.md) · [ADRs](adr/).
