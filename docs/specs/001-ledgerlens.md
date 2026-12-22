# SPEC-001 — LedgerLens: AI-Powered Document Intelligence System

- **Status:** draft → for founder approval (Phase 0)
- **Owner:** orchestrator
- **Brief:** `docs/brief/Ai Engineer Task 1.3.pdf` (Tasks 1–7, deliverables 1–9)
- **North star:** `docs/NORTH-STAR.md`
- **Date:** 2026-12-22

## 1. Problem

A company receives thousands of business documents daily: digital/scanned PDFs (~1,000 pages per
batch), JPG/PNG/TIFF images, XLSX/XLS and CSV files. Staff manually extract invoice details,
verify calculations (including PDF↔PDF and PDF↔Excel cross-checks), and key results into internal
systems — slow and error-prone. LedgerLens automates ingestion, extraction, validation,
cross-verification, correction and search, and exposes everything through a REST API and web UI.

## 2. Goals & non-goals

**Goals:** all 7 brief tasks; offline/local-first (no API keys); high throughput (~1,000-page batch);
reliability on bad input (structured failures, never crashes); strong security; measured evaluation;
polished UI; public live demo; every deliverable in §17.

**Non-goals:** multi-tenant SaaS, training/fine-tuning models, cloud-API dependency, mobile app,
collaboration. Stretch items in §18.

## 3. Personas & core flows

1. **Uploader** drops many files → sees per-file progress → done / needs review / failed.
2. **Reviewer** opens review queue → inspects original page with field evidence highlighted →
   corrects fields inline → resolves/ignores findings → approves. All changes audited.
3. **Analyst** searches (“acme january invoices over 1000”, semantic/keyword/hybrid), filters by
   supplier/date/amount/status, opens source page, exports results.
4. **Integrator** uses the REST API (OpenAPI) with JWT or API tokens: upload, poll, fetch
   extraction, correct, reprocess failed jobs, reconcile documents.
5. **Ops** watches failed jobs, reprocesses, checks metrics/analytics.

## 4. Functional requirements

### FR-1 Document processing (brief Task 1)
| Req | Description |
|---|---|
| FR-1.1 | Accept multi-file uploads: PDF, JPG/JPEG, PNG, TIFF (multi-page), XLSX, XLS, CSV. Validation by extension + magic bytes. |
| FR-1.2 | Digital PDFs: extract text layer + layout blocks + tables with per-block bbox (PyMuPDF). |
| FR-1.3 | Scanned PDFs/images: OCR only pages/images without an adequate text layer (RapidOCR / PP-OCR ONNX, CPU). Preprocess poor quality: auto-rotate/deskew, grayscale, upscale low-DPI, denoise. Quality score per page (resolution, blur, mean OCR confidence). |
| FR-1.4 | Multi-page PDFs: per-page progress; selective OCR; page-parallel processing. |
| FR-1.5 | Spreadsheets: multi-sheet XLSX/XLS (openpyxl read_only/data_only; xlrd for xls), header detection, formula-vs-cached detection, merged cells, typed values; CSV: encoding + delimiter sniffing, header detection. Map sheets/columns to invoice header + line items; flat “one row per invoice” tables supported (multi-record per document). |
| FR-1.6 | Corrupt / hostile input: encrypted or truncated PDF, zero-byte, wrong extension, corrupt zip/OLE, image bombs, empty CSV/XLSX, oversized files, >1000-page PDFs → explicit error codes, status `failed`, no crash/hang; configurable limits. |
| FR-1.7 | Exact dedupe by SHA-256 (content-addressed storage, no re-processing); near-duplicate (perceptual hash for images, fuzzy invoice key) flagged. |
| FR-1.8 | Unified page model: `pages[{page_no, width, height, source(text_layer|ocr), text, blocks[{text, bbox, conf}], quality}]`; persisted for evidence + prompt building. |

### FR-2 AI extraction (brief Task 2)
| Req | Description |
|---|---|
| FR-2.1 | Extract canonical invoice fields: invoice_number, invoice_date, due_date?, supplier_name, supplier_address?, supplier_tax_id?, customer_name, customer_address?, currency, subtotal, tax, total, line_items[{line_no, description, quantity, unit_price, tax_rate?, amount}], document_type. Normalize dates → ISO-8601, currency → ISO-4217, amounts → decimal 2dp. |
| FR-2.2 | Three-tier extraction: **Tier A deterministic** (label-anchored regex/regex + layout/table heuristics — default for clean digital docs, spreadsheets); **Tier B local LLM** (Qwen3-4B-Instruct-2507 Q4_K_M via llama.cpp server, JSON-schema-constrained, temperature 0, chunked, page/line references); **Tier C optional cloud adapter** (interface only; never required). Fusion merges A+B per field. |
| FR-2.3 | **No invented values:** missing/uncertain → `null` with confidence 0 / low; never fabricate. Explicit `null` handling validated by schema + eval hallucination metric. |
| FR-2.4 | Every non-null value carries confidence (0–1) and evidence: page + normalized bbox + snippet + source (`text_layer|ocr|spreadsheet`) or `manual`. LLM evidence mapped from line references to blocks → bbox. |
| FR-2.5 | Long documents: chunked LLM prompts (token budget), header fields from first pages, line items across table pages, dedupe/merge; max LLM time budget with graceful deterministic fallback. LLM unavailable → deterministic result, never failure. |
| FR-2.6 | `document_type` classification: invoice / receipt / spreadsheet_invoice / other / unknown (deterministic signals + LLM when ambiguous). Non-invoices are stored + searchable, flagged `NO_EXTRACTION`. |
| FR-2.7 | Extraction is versioned: every run creates an `extraction_versions` row (provider, model, prompt_version, runtime, raw response digest). Prompts versioned in `apps/api/ledgerlens/ai/prompts/`. |

### FR-3 Validation (brief Task 3)
| Req | Description |
|---|---|
| FR-3.1 | Rule registry (code, severity error/warning/info, `blocks_auto_approval`, message builder) evaluated after extraction and after every correction. |
| FR-3.2 | Rules: `MISSING_REQUIRED_FIELD`, `INVALID_FIELD_FORMAT` (date, currency, negative amount), `DATE_OUT_OF_RANGE`, `LINE_ITEM_MATH` (qty×unit_price≈amount), `SUBTOTAL_MISMATCH` (Σ line amounts ≠ subtotal), `TOTAL_MISMATCH` (subtotal+tax ≠ total; tax-inclusive alternative accepted), `TAX_RATE_MISMATCH`, `DUPLICATE_INVOICE` (normalized supplier+invoice_number across documents), `POSSIBLE_DUPLICATE` (supplier+total+date fuzzy), `DUPLICATE_FILE`, `DUPLICATE_LINE_ITEM`, `CURRENCY_MISSING`, `LOW_CONFIDENCE_FIELD` (< threshold), `LOW_OCR_QUALITY`, `UNREADABLE_PAGES`, `CROSS_DOC_MISMATCH` (from reconciliation), `NO_EXTRACTION`, `INCOMPLETE_TOTALS`. |
| FR-3.3 | Findings persisted (`validation_findings`: code, severity, field, message, expected, actual, status open/resolved/ignored, evidence); resolve/ignore with reason; re-validation preserves resolution history; doc `needs_review` = any open blocking finding. |
| FR-3.4 | Tolerances configurable: `abs_tol=0.02`, `rel_tol=0.001`; thresholds for confidence/quality configurable. |
| FR-3.5 | Review states: `needs_review` → `approved` (manual) / auto-approved (no open blocking findings + completed); corrections keep audit trail. |

### FR-4 Backend API (brief Task 4)
| Req | Description |
|---|---|
| FR-4.1 | REST `/api/v1` (FastAPI, OpenAPI 3.1 at `/docs`): upload (multi-file, 202), list/filter, detail, status, source file, rendered page image, extracted text, corrections (PATCH), revalidate, reprocess, delete, history, export (JSON/CSV/XLSX). |
| FR-4.2 | Review: queue, resolve/ignore finding, approve. Jobs: list failures, detail, reprocess one, reprocess all failed. |
| FR-4.3 | Search: `GET /search` (`mode=keyword|semantic|hybrid`, filters, pagination). Reconcile: create pair, auto-match batch, list reports. |
| FR-4.4 | Stats: overview metrics + trends. Ops: `/health`, `/ready`, `/metrics` (Prometheus), `/system/info`. Realtime: SSE `/events/stream` (document status/stage/progress), polling fallback. |
| FR-4.5 | Background processing: Redis queue + Celery workers; upload acks fast; jobs table tracks attempts/errors; retries with exponential backoff (max 3) for transient errors; permanent errors fail fast; per-doc timeouts. |
| FR-4.6 | Auth: JWT login (seeded admin), refresh, logout; API tokens (create/list/revoke, SHA-256 hashed, shown once). All endpoints except `/health`, `/auth/login`, public demo config require auth. |

### FR-5 Database & search (brief Task 5)
See §6 schema. Keyword search over extracted text + canonical fields; semantic over chunks
(`embeddinggemma-300m` or bge-small via fastembed); hybrid via Reciprocal Rank Fusion (+ optional
reranker `bge-reranker-base` / MiniLM cross-encoder). Filters: doc_type, status, needs_review,
supplier, currency, invoice_date range, total range, created range, batch, validation rule,
has findings. Keyset pagination. Snippets + matched page + score breakdown.

### FR-6 Frontend (brief Task 6)
Vite + React + TypeScript + Tailwind + shadcn-style components + TanStack Query + React Router.
Pages: Login, Dashboard (KPIs, charts, recent, system status), Upload (multi-file dropzone, queue
with SSE progress), Documents (filters, virtualized table, bulk actions, export), Document detail
(PDF.js/image/table viewer with bbox evidence overlay; editable extraction form with confidence
chips; findings panel with resolve/ignore; line items editor; history timeline; reprocess;
reconcile; raw text; export), Review queue (keyboard-driven), Search (keyword/semantic/hybrid toggle,
filters, highlighted snippets), Reconcile (diff view), Jobs/Failures (retry/bulk retry), Settings/API
(tokens, system info, demo/live mode banner). Dark/light, responsive, accessible, loading/empty/error states.
**Demo mode:** static build on GitHub Pages serves a precomputed snapshot (`public/demo/`) with
fixtures, page images and client-side search (MiniSearch) so the full review/search UX works
without a backend; banner explains snapshot vs live.

### FR-7 Testing & evaluation (brief Task 7)
See §12–13.

## 5. Architecture

```
┌──────────────┐  HTTPS   ┌────────────────────────────┐        ┌──────────────────────┐
│ Web SPA      │─────────▶│ FastAPI  /api/v1           │───────▶│ PostgreSQL (ParadeDB)│
│ (Vite/React) │◀─SSE──── │ auth, docs, search, review │        │ + pgvector HNSW      │
│ + demo mode  │          │ reconcile, stats, SSE       │        │ BM25 / tsvector FTS  │
└──────────────┘          └──────────┬─────────────────┘        └──────────▲───────────┘
                                       │ enqueue (Redis)                     │
                                       ▼                                     │
                            ┌────────────────────┐   pipeline stages        │
                            │ Celery workers      │── ingest → parse/OCR ───┤
                            │ (doc queue, llm q)  │   → classify → extract   │
                            └─────┬───────┬──────┘   → validate → index     │
                                  │       │                                  │
                     ┌────────────▼─┐ ┌───▼──────────────┐  ┌───────────────┴────────┐
                     │ Blob storage │ │ llama.cpp server │  │ Embedding/Reranker      │
                     │ (content-    │ │ Qwen3-4B Q4 GGUF │  │ (ONNX, fastembed)       │
                     │ addressed)   │ │ JSON-schema mode │  └────────────────────────┘
                     └──────────────┘ └──────────────────┘
```

**Pipeline stages (per document):** `queued → ingesting → extracting_text → ocr?(needed pages) →
classifying → extracting_fields → validating → indexing → completed | needs_review | failed`.
Every transition writes `document_events` + publishes a Redis event for SSE; `jobs` row records
attempt, timings, error.

**Extraction fusion (auto mode):** deterministic extraction always runs. LLM runs when:
OCR was used for a significant share of text, OR deterministic coverage of core fields is low,
OR deterministic line items are missing/inconsistent, OR `EXTRACTION_MODE` forces it. Field-level
merge: agree → high confidence; deterministic-only with strong pattern + clean text layer → accept;
conflict → prefer LLM for OCR text / deterministic for text layer, flag conflict as warning; LLM
`null` never erases a confident deterministic value; deterministic `null` + plausible LLM value →
accept with lower confidence. Full source trail kept in evidence.

## 6. Data model (PostgreSQL)

| Table | Key columns |
|---|---|
| `users` | id uuid pk, email unique, password_hash, display_name, role, is_active, created_at, last_login_at |
| `api_tokens` | id, user_id fk, name, prefix, token_hash unique, scopes jsonb, created_at, last_used_at, revoked_at, expires_at |
| `batches` | id, name, source, created_by, created_at |
| `documents` | id uuid pk, sha256 unique, filename (sanitized), original_filename, extension, mime_type, size_bytes, page_count, sheet_count, storage_path, batch_id, uploaded_by, status, stage, progress, doc_type, needs_review, review_status (pending|approved|auto_approved), duplicate_of, is_near_duplicate, has_text_layer, ocr_used, ocr_pages, language, quality_score, error_code, error_message, processing_ms, created_at, updated_at, completed_at, metadata jsonb, search_vector tsvector (generated) |
| `jobs` | id uuid pk, document_id fk, type (process|reprocess|reconcile|index), status, attempt, max_attempts, queue, worker, error_code, error_message, queued_at, started_at, finished_at |
| `document_events` | id bigserial, document_id fk, at, actor (system|user id), event_type, detail jsonb |
| `document_pages` | document_id, page_no, width, height, source (text_layer|ocr|image|sheet), text, blocks jsonb (bbox+conf), quality jsonb, char_count, mean_conf; pk (document_id, page_no) |
| `document_chunks` | id bigserial, document_id, page_no, chunk_index, content, token_count, embedding vector(768) (dim per model; migration if changed), tsv tsvector (fallback), UNIQUE(document_id, chunk_index) |
| `extraction_versions` | id bigserial, document_id, version int, is_current bool, origin (ai|manual|reprocess), provider, model, prompt_version, runtime_ms, data jsonb, confidence jsonb, evidence jsonb, line_item_confidence jsonb, warnings jsonb, created_at, created_by; UNIQUE(document_id, version) |
| `invoice_records` | id bigserial, document_id, record_index int=0, extraction_version_id, invoice_number, invoice_number_norm, invoice_date (date), due_date, supplier_name, supplier_name_norm, customer_name, currency, subtotal numeric(18,2), tax numeric(18,2), total numeric(18,2), line_items_count, confidence_overall, invoice_date_iso text? (no: date typed, keep raw in data jsonb) — indexed: (supplier_name_norm), (invoice_number_norm), (invoice_date), (total), (currency), (document_id, record_index) |
| `line_items` | id bigserial, document_id, record_index, extraction_version_id, line_no, description, quantity numeric(18,4), unit_price numeric(18,4), tax_rate numeric(8,4), amount numeric(18,2), confidence jsonb |
| `validation_findings` | id bigserial, document_id, record_index, rule_code, severity, field, message, expected, actual, status (open|resolved|ignored), resolved_by, resolved_at, resolution_note, detail jsonb, extraction_version int, created_at, updated_at; UNIQUE(doc, rule, field, expected, actual, status=open) partial-ish enforced in app |
| `reconciliations` | id uuid pk, batch_id?, source_document_id, target_document_id, status (matched|mismatched|partial|error), score, field_results jsonb, line_item_results jsonb, created_at, created_by |
| `processed_cache` | cache_key (sha256 + stage + params) pk, document_id, result jsonb, created_at — e.g. OCR per page hash, LLM extraction per (sha, prompt_version, model) |

Indexes: documents(status), (needs_review, review_status), (doc_type), (created_at), (batch_id),
GIN(search_vector); invoice_records/supplier etc.; validation_findings(document_id, status),
(rule_code); chunks HNSW on embedding (cosine, m=16, ef_construction=64), GIN on tsv,
(document_id); GIN trigram on supplier_name_norm/invoice_number_norm for fuzzy duplicate lookup.
All schema changes via Alembic migrations.

> **Plan 2 refinement (as built):** `document_pages.blocks` holds `[{text, bbox, conf}]` for
> text-layer/OCR pages and the raw row arrays for `source="sheet"` pages (sheet `width`/`height`
> store column/row counts; `quality` stores sheet name, counts, warnings and encoding/delimiter).
> Multi-record documents (flat spreadsheet tables) store one `extraction_versions` row per record
> with sequential version numbers (all current for the latest run); `GET /documents/{id}` mirrors
> record 0 at top level and lists every record in `records[]`.

## 7. Canonical extraction envelope

```jsonc
{
  "data": {
    "document_type": "invoice",
    "invoice_number": "INV-2026-001",
    "invoice_date": "2026-01-15",
    "due_date": null,
    "supplier_name": "Acme Ltd",
    "supplier_address": null,
    "supplier_tax_id": null,
    "customer_name": "Globex Inc",
    "customer_address": null,
    "currency": "USD",
    "subtotal": 1000.00,
    "tax": 150.00,
    "total": 1150.00,
    "line_items": [
      {"line_no": 1, "description": "Widget", "quantity": 10,
       "unit_price": 100.0, "tax_rate": null, "amount": 1000.0}
    ]
  },
  "confidence": {"invoice_number": 0.97, "total": 0.93, "overall": 0.86},
  "evidence": {
    "invoice_number": [{"page": 1, "bbox": [0.72, 0.08, 0.93, 0.12],
                        "snippet": "Invoice No: INV-2026-001", "source": "text_layer"}],
    "line_items.0.amount": [{"page": 1, "bbox": [...], "snippet": "1,000.00", "source": "text_layer"}]
  },
  "line_item_confidence": [{"description": 0.9, "amount": 0.95}],
  "warnings": []
}
```
`bbox` normalized [x0,y0,x1,y1] in 0–1 page coordinates. Spreadsheet evidence uses
`{"source":"spreadsheet","sheet":"Sheet1","cell":"B4"}`. `null` = not found / uncertain (never a
guess). Money values are JSON numbers rounded to 2 dp, compared with tolerances server-side.

## 8. Validation rules (registry)

| Code | Default severity | Blocks auto-approval | Condition |
|---|---|---|---|
| MISSING_REQUIRED_FIELD | error | yes | invoice_number, invoice_date, supplier_name, or total missing |
| CURRENCY_MISSING | warning | yes | amounts present but currency null |
| INVALID_FIELD_FORMAT | error | yes | unparseable date/currency, negative amount, bad line item |
| DATE_OUT_OF_RANGE | warning | no | date >30 days future or year < 2000 |
| LINE_ITEM_MATH | warning | yes | qty×unit_price ≠ amount beyond tolerance |
| SUBTOTAL_MISMATCH | error | yes | Σ line amounts ≠ subtotal beyond tolerance |
| TOTAL_MISMATCH | error | yes | subtotal+tax ≠ total (tax-inclusive variant accepted) |
| INCOMPLETE_TOTALS | warning | yes | subtotal or tax missing so totals cannot be verified |
| TAX_RATE_MISMATCH | warning | no | stated tax_rate × subtotal ≠ tax |
| DUPLICATE_INVOICE | error | yes | same supplier_norm + invoice_number_norm in another document |
| POSSIBLE_DUPLICATE | warning | yes | same supplier + total + date, different invoice number |
| DUPLICATE_FILE | info | no | exact sha256 upload (returns duplicate_of; not re-processed) |
| DUPLICATE_LINE_ITEM | warning | no | identical description+amount line repeated |
| LOW_CONFIDENCE_FIELD | warning | yes | core field confidence < 0.70 |
| LOW_OCR_QUALITY | warning | yes | page quality/mean OCR conf below threshold |
| UNREADABLE_PAGES | warning | yes | pages with no extractable text after OCR |
| NO_EXTRACTION | error | yes | not an invoice / no fields extractable |
| CROSS_DOC_MISMATCH | error | yes | reconciliation found mismatching fields |

`needs_review` ⇔ any open finding with `blocks_auto_approval=true`. Correcting a field re-runs
validation on the new version; previously resolved findings are kept in history and only re-opened
if the rule fires again with the same key.

> **Plan 3 refinement (as built):** all 18 rules live in `pipeline/validate.py` (`RULE_SPECS`:
> severity + `blocks_auto_approval` as tabled above; thresholds configurable via `LL_VALIDATION_*`
> and `LL_LOW_*`). Finding identity key = `(record_index, rule_code, field, expected, actual)`;
> re-validation keeps open rows, keeps manual-resolved/ignored decisions for the same key, re-opens
> auto-resolved rows when the rule fires again, auto-resolves open rows whose condition no longer
> fires (`resolution_note = "Auto-resolved: condition no longer present"`, `resolved_by =
> "system-auto"`), and creates a new open row for a new key. `NO_EXTRACTION` (doc_type not
> invoice-like, or an invoice-like document with no extractable fields) short-circuits field rules.
> Duplicates are cross-document: `DUPLICATE_INVOICE` = same normalized supplier (canonical legal
> suffix stripped, trigram ≥ 0.85 accepted) + same normalized invoice number; `POSSIBLE_DUPLICATE` =
> same supplier + date + total within tolerance with a different number, or the perceptual/fuzzy
> near-duplicate flag without a key match; `DUPLICATE_LINE_ITEM` is within-record; `DUPLICATE_FILE`
> fires only when `documents.duplicate_of` is set. `PATCH /documents/{id}/extraction` creates a new
> `extraction_versions` row (origin/provider `manual`, edited fields confidence 1.0 + evidence
> `{"source":"manual"}`), updates `invoice_records`/`line_items`, re-validates and audits
> `extraction.updated`; approve requires zero open blocking findings (409 `OPEN_FINDINGS`); reprocess
> creates a `reprocess` job and `origin="reprocess"` versions; `GET /documents/{id}/history` returns
> versions, events and findings (including resolved/ignored).
> **Extraction refinement (Plan 3):** version rows record `provider` (`deterministic` | `hybrid` |
> `manual`), `model`, `prompt_version` (`extract-invoice-v1`), `runtime_ms` and
> `raw_response_digest` (sha256 of the raw LLM response(s); null for deterministic/manual).
> Evidence entries carry `via` (`deterministic` | `llm` | `manual`) and LLM entries carry `line`;
> LLM values are accepted only when a cited line resolves to a real page/bbox and the snippet
> supports the value. `line_items` and `invoice_records.due_date` are persisted; migration
> `7c1e2d3f4a5b`.

## 9. API surface (summary; full OpenAPI generated)

Auth: `POST /auth/login`, `POST /auth/refresh`, `GET /auth/me`; tokens `GET/POST /tokens`, `DELETE /tokens/{id}`.
Documents: `POST /documents` (multipart `files`, `batch_name`), `GET /documents` (filters as §FR-5),
`GET /documents/{id}`, `GET /documents/{id}/status`, `GET /documents/{id}/file`,
`GET /documents/{id}/pages/{n}/image?dpi=`, `GET /documents/{id}/pages` , `GET /documents/{id}/text`,
`PATCH /documents/{id}/extraction` (fields + line_items + reason → new version),
`POST /documents/{id}/revalidate`, `POST /documents/{id}/reprocess`, `POST /documents/{id}/approve`,
`GET /documents/{id}/history`, `DELETE /documents/{id}`; export `POST /export` (filters, format csv|xlsx|json).
Review: `GET /review/queue`; `POST /documents/{id}/findings/{fid}/resolve` (`resolve|ignore`, note).
Jobs: `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/reprocess`, `POST /jobs/reprocess-failed`.
Search: `GET /search?q=&mode=&...filters`.
Reconcile: `POST /reconciliations`, `GET /reconciliations`, `POST /reconciliations/auto`.
Stats/system: `GET /stats/overview`, `GET /stats/timeseries`, `GET /system/info`, `GET /health`,
`GET /ready`, `GET /metrics`, `GET /events/stream` (SSE).
Errors: JSON `{error:{code,message,details?,request_id}}` with proper HTTP status.

## 10. Security requirements

- AuthN/Z on all data endpoints (JWT HS256 short-lived + refresh; API tokens hashed); argon2id password hashes.
- Rate limiting (Redis sliding window; per token/IP): default 120 req/min, uploads 20/min, login 10/min; 429 + Retry-After.
- Upload hardening: allowlist ext+MIME + magic bytes; size caps (100 MB/file, configurable); PDF page cap; image pixel cap; encryption detection; zip-bomb/row/sheet caps for XLSX/CSV; never execute macros/formulas; original filename sanitized and never used as a path (storage key = sha256).
- Sandboxing/limits: per-document timeout, Celery soft limits, bounded worker pools, no shell interpolation of user data.
- Prompt-injection defense: document content treated as untrusted data in delimited block with explicit ignore-instructions system text; LLM output restricted to strict JSON schema; types re-validated; tests with injected adversarial docs prove no instruction following / no leakage.
- Web: CORS allowlist, security headers (CSP, nosniff, frame-deny, referrer-policy), no secrets in frontend, tokens in memory/localStorage with expiry, XSS-safe rendering.
- Secrets only via env (`.env.example` committed, `.env` ignored); structured logs redact tokens/passwords and never log full document text; request IDs; audit trail for corrections/findings/actions.
- Dependency hygiene + no copyleft in shipped code; dataset licenses documented separately (eval only).

## 11. Performance & scalability approach

- Upload fast path: stream to temp → hash → dedupe → persist blob + rows → enqueue → 202 (no CPU work in request).
- OCR only textless pages; render at capped DPI; per-page parallel via process pool; avoid oversubscription (`OMP_NUM_THREADS=1` per worker process); page render + OCR cached by page-image hash.
- Digital PDFs use PyMuPDF C extraction (fast path). 1,000-page digital PDF: single pass text+blocks, batched DB writes, embeddings chunked in batches.
- LLM serialized through a dedicated queue (GPU concurrency 1); cached per (sha256, prompt_version, model); prompt minimization (deterministic first, LLM only when needed); grammar-constrained JSON avoids retries.
- Embeddings via ONNX (batched); HNSW indexes; keyset pagination; covering indexes for list/search; SQL aggregates for stats cached in Redis (short TTL).
- SSE via Redis pub/sub; page images cached on disk; API sync SQLAlchemy sessions + connection pool sized (pool 10 + overflow), gunicorn/uvicorn workers configurable.
- Targets: 1,000-page digital PDF end-to-end ≤ 60 s (goal; measured), scanned ≥ 2 pages/s CPU OCR, API read p95 < 150 ms, search p95 < 300 ms, upload ack < 250 ms. Actuals reported in `docs/BENCHMARKS.md`.
- Hilbert/bench: `scripts/bench.sh`, `eval/harness` with per-stage timings.

## 12. Testing strategy

| Layer | Tools | Scope |
|---|---|---|
| Unit | pytest | normalizers, regex/label extractors, table heuristics, validators (every rule + tolerances), fusion rules, chunker, dedupe keys, schema (Pydantic), tabular parsers, prompt builders |
| Integration (pipeline) | pytest + Postgres/Redis (compose) | each format fixture through Celery task (eager/worker), corrupt/edge corpus, OCR path, LLM mocked + live-smoke (optional, skipped if no model), reprocess, idempotency/caching |
| API | pytest + httpx/TestClient | auth, upload/limits, status, corrections/versioning, findings resolution, search modes, reconcile, jobs, export, rate limits, SSE, error contracts |
| Frontend | Vitest + Testing Library | formatting, confidence/status helpers, store/hooks, search state |
| E2E | Playwright | upload → progress → detail → correction → approve; review queue; search (live + demo mode); reconcile; jobs; auth; screenshot artifacts per run |
| Security/failure | pytest | hostile corpus (magic-byte mismatch, zip bomb, image bomb, truncated PDF, encrypted PDF, prompt-injection docs), authz bypass, rate limit, path traversal |
| Evaluation | eval harness | §13 |
| CI | GitHub Actions | ruff + mypy + pytest (+coverage ≥ 80% core) + vitest + tsc + build + Playwright + docker build + eval smoke |

## 13. Evaluation methodology

- **Corpus A — public labeled accuracy** (no-auth streaming subsets, scripts in `eval/datasets/`):
  CORD-v2 test (receipts: line items, subtotal/tax/total), SROIE (`jsdnrs/ICDAR2019-SROIE`: supplier/date/total), InvoiceOCR-Synth (`alamgirqazi/invoice-ocr-synthetic`: invoice#, customer, currency, line items). Adapters map GT → canonical fields; fields absent from a dataset’s GT are excluded from that dataset’s denominators. Licenses recorded in `docs/EVALUATION.md`; raw data not redistributed.
- **Corpus B — degraded scans:** Amazon ConfBench (`amazon/ConfBench`, CC-BY-NC-4.0, eval-only): original + 2 degradation variants for a fixed subset; metrics: total/amount extraction, OCR CER/WER vs original text where available.
- **Corpus C — synthetic controlled suite (ours, fully committed generator + seed):** ≥ 150 invoices across ≥ 10 layouts as digital PDF, scanned/degraded PDF, JPG/PNG/TIFF, XLSX (multi-sheet, key-value + line-item table, flat table), CSV; GT JSON; injected anomalies (missing fields, arithmetic errors, duplicates, tax-rate errors, bad dates) for validation detection/FPR; paired PDF↔XLSX/CSV with 20 % perturbed negatives for reconciliation TPR/FPR/F1; adversarial prompt-injection docs; corrupt/edge files.
- **Corpus D — stress/perf:** generated 1,000-page digital PDF + scanned-page batch; 200-doc concurrent upload; load test (backend read/search); per-stage timings, throughput, p50/p95, memory; API latency under concurrency (k6 or locust or asyncio bench).
- **Metrics:** field-level exact-normalized accuracy, fuzzy accuracy, precision/recall/F1 (only on GT-present fields); line-item field F1 + table exact-match; **hallucination rate** (non-null where GT null); document success rate & failure rate by error class; validation detection rate & false-positive rate; reconciliation precision/recall; processing time per stage/format; throughput; API p95; search ranking on a small labeled query set (MRR/nDCG@10) keyword vs semantic vs hybrid; ablations (deterministic-only vs hybrid; OCR preprocessing on/off; degradation levels).
- **Reproducibility:** `uv run python -m eval.harness --corpus all --seed 42 --out eval/reports/<ts>/`; committed summary JSON + charts in `docs/assets/eval/`; report `docs/EVALUATION.md` with actual numbers and limitations. Smoke subset (`--suite smoke`, ≤2 min) runs in CI.

## 14. Deployment / repo layout

Monorepo `/home/shafin/projects/ledgerlens`:
```
apps/api/        FastAPI + Celery worker + pipeline (Python 3.12, uv)
apps/web/        Vite + React + TS SPA (demo snapshot + live mode)
deploy/          docker-compose.yml, Dockerfile.api, nginx.conf (web+proxy), optional llm profile
eval/            datasets/ synth/ harness/ reports/
scripts/         gates/task-gate.sh, smoke.sh, bench.sh, dev.sh
docs/            NORTH-STAR, spec, plans, adr, reports, ARCHITECTURE, SCHEMA, EVALUATION, AI_DISCLOSURE, PROMPTS
state/           session-state.json, handoff/
```
Compose services: `db` (ParadeDB/pgvector), `redis`, `api`, `worker`, `worker-llm` (concurrency 1, optional queue), `web` (nginx serving built SPA + /api proxy), `llm` (llama-server, optional profile `llm` — host-native GPU server is the default dev path). `.env.example` documents every var. Local dev via `uv`/`npm`; full stack via one `docker compose up --build`.
Public delivery: GitHub repo `ibraramin/ledgerlens` (public) + GitHub Pages static demo (snapshot mode) deployed via Actions. A hosted live backend requires an extra account (HF Spaces/Fly/Render) — optional stretch, asked at delivery.

## 15. AI stack (local, offline)

| Role | Primary | Fallback |
|---|---|---|
| OCR | RapidOCR + onnxruntime (PP-OCRv6 small ONNX, CPU) | PP-OCRv5 mobile ONNX |
| LLM | Qwen3-4B-Instruct-2507 Q4_K_M GGUF via llama.cpp server (CUDA offload, JSON-schema response_format, `--jinja`) | Phi-4-mini-instruct / Gemma-3-4b Q4; T=0 |
| Embeddings | embeddinggemma-300m (fastembed ONNX, 768d, MRL 512) | bge-small-en-v1.5 (384d) |
| Reranker | bge-reranker-base cross-encoder (top 25) | ms-marco-MiniLM-L-6-v2 |
| Vector/lexical | ParadeDB Postgres (pg_search BM25 + pgvector HNSW) | plain Postgres tsvector + pgvector |

Providers behind interfaces (`ocr.py`, `llm.py`, `embeddings.py`) with config env; no cloud keys required.
Model downloads via `scripts/setup_models.sh` (idempotent, checksums) — not committed to git.

## 16. Risks & assumptions (top)

1. **Weakest assumption:** Qwen3-4B Q4 on 4 GB VRAM gives adequate invoice-field accuracy/latency on OCR text. *Mitigation:* deterministic tier always works; LLM only where needed; measured in P7; push-down to 1.5B/Phi-4-mini fallback; optional cloud adapter if user later supplies a key.
2. Dataset availability/terms change → adapters isolate; synthetic corpus C is self-contained fallback; download early (P2).
3. Docker GPU unavailable → llama.cpp runs host-native; compose `llm` profile optional/CPU-capable.
4. Python 3.14 system default → `.python-version` pins 3.12 via uv.
5. Time (5 days) → roadmap cut-lines; never cut deliverables/tests/eval/walkthrough/security basics.
6. 4 GB VRAM OOM → `-ngl` tunable, KV cache q8_0, context 4096, single concurrency.

## 17. Deliverable traceability (brief → artifact)

| # | Brief deliverable | Artifact |
|---|---|---|
| 1 | Git repository | public `github.com/ibraramin/ledgerlens` (commit per task; brief + docs included) |
| 2 | README + setup | `README.md` (quickstart, Docker, local dev, env vars, demo, links) |
| 3 | Architecture diagram + DB schema | `docs/ARCHITECTURE.md`, `docs/SCHEMA.md`, `docs/assets/architecture.*` |
| 4 | Working backend API + frontend | `apps/api` (OpenAPI), `apps/web` (live via compose + public GH Pages demo) |
| 5 | PDF/image/Excel/CSV pipelines | `apps/api/ledgerlens/pipeline/` + `docs/PIPELINES.md` |
| 6 | Automated tests + results | `apps/api/tests`, `apps/web` tests + Playwright, `docs/TESTING.md`, CI runs |
| 7 | Evaluation report with measured metrics | `docs/EVALUATION.md`, `docs/BENCHMARKS.md`, `eval/reports/` |
| 8 | Recorded walkthrough | `docs/WALKTHROUGH.md` (script + video link in README) |
| 9 | AI prompts + AI-assisted dev disclosure | `docs/AI_DISCLOSURE.md`, `docs/PROMPTS.md`, versioned prompts in repo |

## 18. Stretch backlog (only after all deliverables are green)

Natural-language search query planner (local LLM → filters), RAG Q&A over documents, webhooks
(HMAC) on completion, correction-memory few-shot examples, multi-currency normalization table,
DocILE dataset (token-gated), hosted live backend, OpenTelemetry traces, k6 autoscaling demo.
