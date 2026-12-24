# LedgerLens Database Schema

**Status:** reflects migrations through `b3c4d5e6f7a8` (Plan 4 head; no schema migrations were
added in Plans 5–7 and `alembic check` is clean). Source of truth:
`apps/api/ledgerlens/models.py` and `apps/api/migrations/versions/*.py`.

## Overview

One **PostgreSQL 19** instance (`paradedb/paradedb:0.28.3-pg19`, pinned in
`deploy/docker-compose.yml`) hosts every datastore concern:

- **Relational data** — documents, pages, jobs, audit events, extraction records, findings,
  batches, reconciliations, users/API tokens.
- **pgvector** — `document_chunks.embedding vector(768)` with HNSW cosine index (`m=16`,
  `ef_construction=64`); 768-d matches default `google/embeddinggemma-300m` and fallback `hash-768-v1`.
- **pg_search (ParadeDB) BM25** — `ix_document_chunks_content_bm25` (`USING paradedb (id, content)`),
  created only when the `pg_search` extension is available; fallback is `tsvector` + `ts_rank_cd`.
- **pg_trgm** — GIN trigram indexes on supplier/invoice-number norm keys for fuzzy matching; **JSONB**
  holds extraction envelopes, evidence, finding detail, reconciliation results, cache and metadata.

**Schema ownership.** Alembic owns the production schema (`apps/api/migrations/env.py`,
`target_metadata = Base.metadata`). Tests create the schema directly from `Base.metadata`
(`apps/api/tests/conftest.py`: `drop_all` / `create_all`). `scripts/alembic_check.sh` runs
`alembic upgrade head` and `alembic check`; `env.py`'s `include_object` excludes
`ix_document_chunks_content_bm25` because autogenerate cannot represent the `paradedb` access
method. The migration chain is linear: `2eb8b36c02af → 85f5e84277fc → dfdf907311e1 →
7c1e2d3f4a5b → b3c4d5e6f7a8`.

**Conventions.** UUID primary keys are generated in Python (`uuid4`, no DB default); bigint primary
keys are `bigserial` (`autoincrement=True`). Timestamps are `timestamptz` with
`server_default now()`; `updated_at` also has an ORM `onupdate`. Below, "ORM default" means a
SQLAlchemy Python-side default with **no** database `server_default`; "DB default" means the
migration defines a `server_default`.

## Entity–relationship diagram

![LedgerLens ER diagram](assets/schema.png)

Source: [`assets/schema.dot`](assets/schema.dot) · Vector: [`assets/schema.svg`](assets/schema.svg)
(PNG embedded at 140 dpi). All 14 tables and FKs are shown; edge labels name the `ON DELETE`
action, dotted edges mark logical references without an FK (`validation_findings.extraction_version`
→ `extraction_versions.version`), and `duplicate_of` is a self-reference.

Regenerate after schema changes:

```bash
dot -Tsvg docs/assets/schema.dot -o docs/assets/schema.svg
dot -Tpng -Gdpi=140 docs/assets/schema.dot -o docs/assets/schema.png
```

## Data dictionary

### `documents` — uploaded source documents

One row per accepted upload; `sha256` deduplicates exact bytes (re-uploading returns the existing
row in `duplicates[]` and creates no job).

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id` | uuid | PK | app-generated `uuid4` |
| `sha256` | varchar(64) | NOT NULL, UNIQUE | SHA-256 hex of file bytes; exact-duplicate key |
| `filename`, `original_filename` | varchar(255) | NOT NULL | sanitized basename (`_sanitize_upload_name`: strips directories, keeps suffix, caps at 255); download uses `original_filename` |
| `extension`, `mime_type`, `size_bytes` | varchar(16) / varchar(128) / bigint | NOT NULL | lowercased suffix incl. dot (e.g. `.pdf`), MIME from extension map after magic check, uploaded byte length |
| `page_count`, `sheet_count` | integer | NULL | PDF/image page count; sheet count for spreadsheets; NULL until parsed |
| `storage_path` | varchar(512) | NOT NULL | blob-store relative path; delete unlinks only if no other document references it |
| `batch_id`, `uploaded_by` | uuid / varchar(64) | NULL, FK → `batches.id` ON DELETE SET NULL / NULL | optional batch; actor label at upload; `language` varchar(16) is reserved and not populated |
| `status` | varchar(32) | NOT NULL, ORM `queued` | `queued` \| `processing` \| `completed` \| `failed` |
| `stage` | varchar(32) | NOT NULL, ORM `queued` | `queued` → `extracting_text` → `extracting_fields` → `validating` → `indexing` → `done`; `failed` on terminal error |
| `progress` | smallint | NOT NULL, ORM `0` | 0–100 in phase buckets (text/OCR 5–49, fields 50, validating 80, indexing 90, done 100) |
| `doc_type`, `quality_score` | varchar(32) / float | NULL | `document_type` of record 0 (`invoice`, `receipt`, `spreadsheet_invoice`, `other`, `unknown`) set at completion; parser/OCR quality score |
| `needs_review`, `review_status` | boolean / varchar(32) | NOT NULL, ORM `false` / `pending` | `needs_review` ⇔ any open finding whose rule blocks auto-approval; review status `pending` \| `approved` \| `auto_approved` |
| `has_text_layer`, `ocr_used`, `ocr_pages` | boolean / boolean / integer | NULL / NOT NULL ORM `false` / NULL | text-layer signal (NULL for spreadsheets), OCR-applied flag, OCR page count |
| `is_near_duplicate` | boolean | NOT NULL, ORM `false` | perceptual dHash and/or fuzzy invoice-key signal |
| `metadata` | jsonb | NULL | ORM attribute `doc_metadata`: parser/classification data, indexing summary, `search_text` (rebuilt after extraction/corrections) |
| `search_vector` | tsvector | GENERATED stored | `to_tsvector('simple', coalesce(metadata->>'search_text',''))` |
| `duplicate_of` | uuid | NULL, FK → `documents.id` (no cascade) | self-reference detached by API before delete; upload returns duplicate marker in the response only (not persisted); `DUPLICATE_FILE` validation reads this column |
| `error_code`, `error_message` | varchar(64) / text | NULL | pipeline error code (e.g. `UNREADABLE_PDF`, `TIMEOUT`) and message (`INTERNAL_ERROR` exposes a generic API message) |
| `processing_ms` | integer | NULL | end-to-end worker duration |
| `created_at`, `updated_at` | timestamptz | NOT NULL, DB `now()` | `updated_at` has ORM `onupdate`; `completed_at` timestamptz NULL is set on terminal success/failure |

### `document_pages` — unified page model

One row per PDF page, OCR'd image page, or spreadsheet sheet. PK `(document_id, page_no)`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `document_id` | uuid | PK, FK → `documents.id` ON DELETE CASCADE | owning document |
| `page_no` | integer | PK | 1-based page/sheet number |
| `width`, `height`, `source`, `text` | float / float / varchar(16) / text | NOT NULL; ORM `0.0` / `""` | dimensions (col/row counts for sheets); `text_layer` \| `ocr` \| `sheet`; normalized text |
| `blocks`, `quality` | jsonb | NOT NULL, ORM `[]` / `{}` | `[{text, bbox, conf}]` for text/OCR pages or raw row arrays for sheets; page quality flags or sheet name/counts/warnings/encoding |
| `char_count`, `mean_conf` | integer / float | NOT NULL ORM `0` / NULL | non-whitespace char count; mean OCR confidence when OCR ran |

### `document_chunks` — retrieval chunks with embeddings

Deterministic `chunk-v1` chunks: page-aligned, ~400 whitespace tokens with 60-token overlap, rebuilt
on every pipeline run/reprocess (`index_document` deletes and re-inserts). PK `id`;
`UNIQUE(document_id, chunk_index)`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `document_id` | bigint / uuid | PK autoincrement / NOT NULL FK → `documents.id` ON DELETE CASCADE | chunk id used by BM25 `pdb.score(id)`; owning document |
| `page_no`, `chunk_index` | integer | NOT NULL | source page; sequential chunk number per document |
| `content`, `token_count` | text / integer | NOT NULL; DB `0` | chunk text for snippets/display/rerank; whitespace-token count |
| `embedding`, `embedding_model` | vector(768) / varchar(128) | NULL | pgvector embedding and model name (`google/embeddinggemma-300m` or fallback `hash-768-v1`); semantic search filters on model |
| `tsv`, `created_at` | tsvector / timestamptz | GENERATED stored / NOT NULL DB `now()` | `to_tsvector('simple', coalesce(content,''))` lexical fallback; row creation time |

### `processed_cache` — stage result cache

Content-addressed cache for expensive stage results. PK `cache_key`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `cache_key` | varchar(128) | PK | digest key: e.g. `emb:<sha256(model\|content)>` for embeddings; OCR page cache keys (page hash + pipeline/engine versions + preprocess params + DPI bucket); LLM extraction keys (`sha256(document)\|prompt_version\|model\|chunk index\|chunk prompt digest`) |
| `document_id` | uuid | NULL, FK → `documents.id` ON DELETE SET NULL | provenance only; cache rows survive document deletion |
| `result`, `created_at` | jsonb / timestamptz | NOT NULL ORM `{}` / DB `now()` | stage-specific payload (e.g. `{"embedding": [...]}`) and creation time |

### `jobs` — processing work records

One row per processing/reprocessing request; retries update the same job (`attempt`). PK `id`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `document_id` | uuid | PK / NOT NULL FK → `documents.id` ON DELETE CASCADE | job id and target document |
| `type`, `queue`, `status` | varchar(32) / varchar(32) / varchar(16) | NOT NULL, ORM `process` / `doc` / `queued` | types `process` and `reprocess`; queue label; `queued` \| `running` \| `succeeded` \| `failed` |
| `attempt`, `max_attempts`, `worker` | integer / integer / varchar(128) | NOT NULL ORM `1` / `3` / NULL | retry accounting for transient failures; worker hostname recorded on claim |
| `error_code`, `error_message` | varchar(64) / text | NULL | terminal failure details (message truncated to 2000 chars); `queued_at` timestamptz DB `now()`, `started_at`/`finished_at` NULL mark claim and terminal times |

### `document_events` — audit trail

Append-only audit log per document (source for `GET /documents/{id}/history`). PK `id`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `document_id` | bigint / uuid | PK autoincrement / NOT NULL FK → `documents.id` ON DELETE CASCADE | monotonic ordering key; owning document |
| `at`, `actor` | timestamptz / varchar(64) | NOT NULL DB `now()` / ORM `system` | event time; `system` or `user` |
| `event_type` | varchar(64) | NOT NULL | e.g. `document.uploaded`, `stage.*`, `stage.extracting_text.progress`, `extraction.created`, `extraction.updated`, `validation.revalidated`, `document.indexed`, `document.completed`, `document.failed`, `finding.resolved`, `finding.ignored`, `document.approved`, `document.reprocess_requested`, `job.reprocess_requested`, `job.retry_scheduled`, `document.recovered` |
| `detail` | jsonb | NOT NULL, ORM `{}` | event-specific payload (progress, changed fields, error code, counts) |

### `extraction_versions` — immutable canonical extraction envelopes

Every pipeline extraction, reprocess and manual correction appends a version; older versions are
kept for history. Multi-record documents store one version row per record with sequential numbers;
all rows of the latest run carry `is_current=true`. `UNIQUE(document_id, version)`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `document_id` | bigint / uuid | PK autoincrement / NOT NULL FK → `documents.id` ON DELETE CASCADE | version id (referenced by `invoice_records`, `line_items`) and owning document |
| `version`, `is_current` | integer / boolean | NOT NULL; ORM `true` | per-document sequence; previous current rows set false on new version |
| `origin`, `provider` | varchar(16) / varchar(32) | NOT NULL, ORM `ai` / `deterministic` | origin `ai` (initial pipeline) \| `reprocess` \| `manual`; provider `deterministic` \| `hybrid` \| `manual` |
| `model`, `prompt_version`, `runtime_ms` | varchar(128) / varchar(64) / integer | NULL | LLM identifiers and runtime; NULL for deterministic/manual |
| `data`, `confidence`, `evidence` | jsonb | NOT NULL, ORM `{}` | canonical envelope: field values, per-field confidence, bbox/line evidence |
| `line_item_confidence`, `warnings`, `raw_response_digest` | jsonb / jsonb / varchar(64) | NULL | per-line-item confidence list; warnings list; SHA-256 of raw LLM response(s), NULL for deterministic/manual (raw response text not stored) |
| `created_at`, `created_by` | timestamptz / varchar(64) | NOT NULL DB `now()` / NULL | creation time; `user` for manual corrections |

### `invoice_records` — normalized canonical fields per document record

Denormalized current values for filters, analytics, duplicate detection, reconciliation and
`GET /documents` joins. `UNIQUE(document_id, record_index)`; PK `id`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `document_id` | bigint / uuid | PK autoincrement / NOT NULL FK → `documents.id` ON DELETE CASCADE | record id; owning document |
| `record_index` | integer | NOT NULL, ORM `0` | record position (multi-record spreadsheets; part of `UNIQUE(document_id, record_index)`) |
| `invoice_number`, `supplier_name`, `customer_name` | varchar(128) / varchar(255) / varchar(255) | NULL | canonical display values |
| `invoice_number_norm`, `supplier_name_norm` | varchar(128) / varchar(255) | NULL | normalized keys for duplicate/fuzzy/reconciliation matching |
| `invoice_date`, `due_date` | date | NULL | parsed dates |
| `currency` | varchar(3) | NULL | uppercased code |
| `subtotal`, `tax`, `total` | numeric(18,2) | NULL | rounded money values |
| `line_items_count`, `confidence_overall`, `extraction_version_id` | integer / float / bigint | NOT NULL ORM `0` / NULL / NOT NULL FK → `extraction_versions.id` ON DELETE CASCADE | line-item count; `confidence.overall`; producing version |

### `line_items` — persisted line items per extraction version

Appended per version (`persist_line_items`); older versions' rows remain. PK `id`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `document_id`, `extraction_version_id` | bigint / uuid / bigint | PK / NOT NULL FKs ON DELETE CASCADE | line item id, owning document, producing version |
| `record_index`, `line_no`, `description`, `confidence` | integer / integer / text / jsonb | NOT NULL ORM `0` / `1` / NULL / NULL | record position, line number, description (truncated to 2000 chars), per-field confidence dict |
| `quantity`, `unit_price`, `tax_rate`, `amount` | numeric(18,4) / numeric(18,4) / numeric(8,4) / numeric(18,2) | NULL | quantity, prices and amount |

### `validation_findings` — validation results with resolution history

Findings are never deleted; re-validation diffs against existing rows using the application
identity key `(record_index, rule_code, field, expected, actual)` (no DB unique constraint). PK `id`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `document_id`, `record_index` | bigint / uuid / integer | PK / NOT NULL FK → `documents.id` ON DELETE CASCADE / NOT NULL ORM `0` | finding id, owning document, record position (identity key component) |
| `rule_code`, `severity`, `field` | varchar(64) / varchar(16) / varchar(64) | NOT NULL / NOT NULL / NULL | one of the 18 §8 rules (e.g. `TOTAL_MISMATCH`, `DUPLICATE_INVOICE`, `CROSS_DOC_MISMATCH`); `error` \| `warning` \| `info`; canonical field when field-scoped |
| `message`, `expected`, `actual` | text / varchar(255) / varchar(255) | NOT NULL / NULL / NULL | human message and compared values truncated to 255 chars |
| `status` | varchar(16) | NOT NULL, ORM `open` | `open` \| `resolved` \| `ignored` |
| `resolved_by`, `resolution_note`, `resolved_at` | varchar(64) / text / timestamptz | NULL | `user` for manual resolve/ignore (note required), `system-auto` for auto-resolution (`"Auto-resolved: condition no longer present"`) |
| `detail`, `extraction_version` | jsonb / integer | NULL | rule-specific context; logical version number at last evaluation (no FK) |
| `created_at`, `updated_at` | timestamptz | NOT NULL, DB `now()` | `updated_at` has ORM `onupdate` |

### `reconciliations` — cross-document reconciliation results

One row per source/target document-record pair; a new reconciliation for the same pair deletes the
prior row and inserts the replacement (`create_reconciliation`). PK `id`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `batch_id` | uuid / uuid | PK / NULL FK → `batches.id` ON DELETE SET NULL | app-generated `uuid4`; explicit batch or inherited from source doc when source/target share one |
| `source_document_id`, `target_document_id` | uuid | NOT NULL, FKs → `documents.id` ON DELETE CASCADE | compared documents |
| `source_record_index`, `target_record_index` | integer | NOT NULL, DB `0` | compared record positions |
| `status` | varchar(16) | NOT NULL | produced as `matched` \| `partial` \| `mismatched`; API status filter also accepts `error` |
| `score` | float | NOT NULL, DB `0` | matched units / total units (fields + line-item units), rounded to 4 dp |
| `field_results`, `line_item_results` | jsonb | NOT NULL, DB `'[]'::jsonb` / `'{}'::jsonb` | field list `{field, source_value, target_value, status, method}` over 6 text/date + 3 numeric fields (`method`: `exact`, `tolerance`, `normalized`, `fuzzy`, `missing`, `both_missing`); line-item `{status, source_count, target_count, matched_count, mismatched_count, pairs[], unmatched_source[], unmatched_target[]}` from greedy multiset matching |
| `created_at`, `created_by` | timestamptz / varchar(64) | NOT NULL DB `now()` / NULL | `created_by` is `user` or `auto` |

### `batches` — optional upload batches

Groups documents uploaded together (`batch_name`). `name` is not unique; upload reuses the most
recent batch with the same name. PK `id`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `name` | uuid / varchar(255) | PK / NOT NULL | app-generated `uuid4`; batch label |
| `source`, `created_by` | varchar(32) / varchar(64) | NOT NULL DB `upload` / NULL | origin label; actor label |
| `created_at` | timestamptz | NOT NULL, DB `now()` | creation time |

### `users` — authentication principals

Created by migration `b3c4d5e6f7a8`; populated by the P6 auth seed. PK `id`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `email` | uuid / varchar(255) | PK / NOT NULL UNIQUE | user id; login identifier |
| `password_hash` | varchar(255) | NOT NULL | argon2id hash (salt + parameters embedded) |
| `display_name`, `role`, `is_active` | varchar(128) / varchar(32) / boolean | NULL / NOT NULL DB `user` / NOT NULL DB `true` | optional display name; admin role gates `GET /api/v1/admin/stats`; disabled accounts cannot authenticate |
| `created_at`, `last_login_at` | timestamptz | NOT NULL DB `now()` / NULL | creation and last login timestamps |

### `api_tokens` — hashed API tokens

Tokens `ll_<prefix>_<secret>` are shown once at creation; only prefix and SHA-256 hash are stored.
PK `id`.

| Column | Type | Null / default | Notes |
|---|---|---|---|
| `id`, `user_id` | uuid | PK / NOT NULL FK → `users.id` ON DELETE CASCADE | token id and owner |
| `name`, `prefix` | varchar(128) / varchar(16) | NOT NULL | human label; displayed prefix `ll_` + 8 hex chars (not unique) |
| `token_hash`, `scopes` | varchar(64) / jsonb | NOT NULL UNIQUE / NOT NULL DB `'[]'::jsonb` | SHA-256 hex of full token; scope list (empty/absent defaults to `["read","write"]` on auth; method-based enforcement) |
| `created_at`, `last_used_at`, `revoked_at`, `expires_at` | timestamptz | NOT NULL DB `now()` / NULL | lifecycle timestamps; revocation is idempotent |

## Index & query rationale

| Index / constraint | Table (migration) | Why it exists / how queries use it |
|---|---|---|
| `ix_document_chunks_embedding_hnsw` (`USING hnsw`, `vector_cosine_ops`, `m=16`, `ef_construction=64`) | `document_chunks` (`b3c4d5e6f7a8`) | Semantic leg: `embedding <=> query` ordered ascending, score `1 - distance`; `search_semantic` sets `SET LOCAL hnsw.ef_search` (default 64) and filters `embedding IS NOT NULL`, `embedding_model = <model>` |
| `ix_document_chunks_content_bm25` (`USING paradedb (id, content)`) | `document_chunks` (`b3c4d5e6f7a8`, only if `pg_search` available) | BM25 keyword leg: `content ||| terms`, ordered by `pdb.score(id)`; excluded from Alembic autogenerate |
| `ix_document_chunks_tsv_gin` (GIN on generated `tsv`) | `document_chunks` (`b3c4d5e6f7a8`) | Fallback keyword leg when ParadeDB fails/unavailable: `tsv @@ websearch_to_tsquery('simple', terms)` + `ts_rank_cd` |
| `ix_documents_search_vector` (GIN on generated `search_vector`) | `documents` (`b3c4d5e6f7a8`) | Canonical keyword leg (`_canonical_search_candidates`) over `metadata->>'search_text'`; catches PATCH-corrected fields absent from page text; merged with chunk leg |
| `uq_document_chunks_doc_index`, `ix_document_chunks_document_id`, `ix_document_chunks_document_page` | `document_chunks` (`b3c4d5e6f7a8`) | Per-document chunk replacement/reuse; canonical-leg first-chunk lookup ordered by `chunk_index` |
| `ix_invoice_records_supplier_norm_trgm`, `_number_norm_trgm` (GIN `gin_trgm_ops`) + B-tree `_supplier_norm`, `_number_norm`, `_invoice_date`, `_total`, `_currency` | `invoice_records` (`2eb8b36c02af`, `7c1e2d3f4a5b`, `b3c4d5e6f7a8`) | Fuzzy duplicate detection (supplier similarity ≥ 0.85) and reconciliation matching; exact duplicate/auto-match lookups; FR-5 filters (supplier substring LIKE, date range, total range, currency) |
| `uq_invoice_records_doc_record` (`document_id`, `record_index`) | `invoice_records` (`2eb8b36c02af`) | One current record per record slot; per-document reads and record-0 joins |
| `ix_documents_status`, `_needs_review`, `_created_at`, `_doc_type`, `_review_status`, `ix_documents_review_state`, `_batch_id`; `documents.sha256` UNIQUE | `documents` (`2eb8b36c02af`, `b3c4d5e6f7a8`) | Review queue, dashboard/stats counts, list filters/sorts, batch filtering; exact-duplicate upload short-circuit and race-safe retry (`IntegrityError`) |
| `ix_validation_findings_document_id`, `_rule_code`, `_document_status` | `validation_findings` (`2eb8b36c02af`, `b3c4d5e6f7a8`) | History per document, stats open-by-rule, filter `has_findings` / `validation_rule` EXISTS subqueries |
| `uq_extraction_versions_doc_version`, `ix_extraction_versions_document_id` | `extraction_versions` (`2eb8b36c02af`) | Version numbering correctness under the `SELECT … FOR UPDATE` document row lock; current/history lookup |
| `ix_line_items_document_id`, `ix_line_items_document_record` | `line_items` (`7c1e2d3f4a5b`) | Per-document and per-record line item reads |
| `ix_reconciliations_source_document_id`, `_target_document_id`, `_batch_id`, `_status`, `_created_at` | `reconciliations` (`b3c4d5e6f7a8`) | List filters and `created_at DESC, id DESC` ordering |
| `ix_jobs_document_id`, `ix_jobs_status` | `jobs` (`2eb8b36c02af`) | Job list filters, reprocess-failed scans, stats queue-depth counts |
| `ix_document_events_document_id`, `ix_document_pages_document_id`, `ix_batches_created_at`, `ix_api_tokens_user_id` | `document_events`, `document_pages`, `batches`, `api_tokens` (`2eb8b36c02af`, `85f5e84277fc`, `b3c4d5e6f7a8`) | History ordered by event id; pages explicit document index alongside PK `(document_id, page_no)`; batch recency; tokens per user |

**Query paths.** `/search` runs the keyword leg (chunk BM25/tsv + canonical `documents.search_vector`
leg), optional semantic leg (HNSW), document-level RRF fusion (`k=60`), and optional top-25 rerank;
filters are SQL conditions over `documents`, `invoice_records` EXISTS and `validation_findings`
EXISTS applied to both legs before ranking. Candidate lists are capped by `search_candidate_limit`
(default 500 per leg). **Pagination:** search emits keyset-style cursors over the ranked candidate
list (score + `document_id` keyset, or a position cursor when reranking) bound to a hash of
query/mode/rerank/filters; invalid or mismatched cursors return 422 `INVALID_CURSOR`. List
endpoints (`/documents`, `/jobs`, `/reconciliations`) use `limit`/`offset` ordered by indexed
columns (no SQL row-comparison keyset index exists).

## Migration history

All files live in [`apps/api/migrations/versions/`](../apps/api/migrations/versions/). Linear chain,
oldest first:

| Revision | Down revision | Purpose |
|---|---|---|
| `2eb8b36c02af` | — | Initial walking-skeleton schema: `documents`, `jobs`, `document_events`, `extraction_versions`, `invoice_records`, `validation_findings` and their first indexes |
| `85f5e84277fc` | `2eb8b36c02af` | Plan 2 ingestion/parsing: `document_pages`, `processed_cache`; `documents.{sheet_count, ocr_pages, quality_score, metadata}` |
| `dfdf907311e1` | `85f5e84277fc` | Plan 2: `documents.is_near_duplicate` (added NOT NULL with temporary `false` server default, then default dropped) |
| `7c1e2d3f4a5b` | `dfdf907311e1` | Plan 3: `line_items`; `validation_findings.resolved_by`; `extraction_versions.raw_response_digest`; `invoice_records.due_date`; `ix_invoice_records_total` |
| `b3c4d5e6f7a8` | `7c1e2d3f4a5b` | Plan 4 (head): extensions `vector`, `pg_trgm` (+ conditional `pg_search`); `batches`, `users`, `api_tokens`, `document_chunks`, `reconciliations`; `documents.{batch_id, uploaded_by, language, search_vector}`; GIN/HNSW/trigram/BM25 and review/invoice filter indexes |

No schema migrations were added after `b3c4d5e6f7a8` (Plans 5–7 verified with `alembic check`).

## Lifecycle notes

- **Corrections (`PATCH /documents/{id}/extraction`).** Takes a `FOR UPDATE` row lock on the
  `documents` row, appends a new `extraction_versions` row (`version = max+1`, `origin='manual'`,
  `provider='manual'`, edited fields confidence 1.0, `created_by='user'`), flips the previous current
  version to `is_current=false`, updates `invoice_records` and inserts new `line_items`, refreshes
  `metadata.search_text`, recomputes near-duplicate state, re-validates findings and records
  `extraction.updated`. Nothing is deleted; full history is retained.
- **Reprocess (`POST /documents/{id}/reprocess` or failed-job reprocess).** Creates a new `jobs` row
  (`type='reprocess'`, originals kept), resets the document to `queued` (`progress=0`,
  `review_status='pending'`, clears error/completed/processing fields) and re-runs the pipeline:
  new `reprocess` versions, previous current versions set false, `invoice_records` updated in
  place, new `line_items`, findings diffed, chunks replaced.
- **Finding auto-resolution.** Re-validation keeps open rows with the same key and manual
  `resolved`/`ignored` decisions, re-opens auto-resolved rows when the rule fires again, and
  auto-resolves open rows whose condition no longer fires (`resolved_by='system-auto'`).
  `needs_review` is recomputed from open blocking findings; manual approval is preserved unless a
  blocking finding appears.
- **Cascade deletes.** `DELETE /api/v1/documents/{id}` (allowed only for `completed`/`failed`)
  cascades to `document_pages`, `document_chunks`, `jobs`, `document_events`,
  `extraction_versions`, `invoice_records`, `line_items`, `validation_findings` and both sides of
  `reconciliations`; `processed_cache.document_id` and `documents.batch_id` are set NULL;
  `documents.duplicate_of` is detached by the API before delete (no `ON DELETE` action);
  `processed_cache` rows are retained.
- **Blob lifecycle.** Original files live in the blob store keyed by SHA-256 in
  `documents.storage_path` (not a table). Deletion unlinks the blob only when no other document
  references the path (best-effort after commit); upload commits blobs under a transaction-scoped
  Postgres advisory lock shared with the orphan-blob GC. Rendered page PNGs are a separate on-disk
  cache under `renders/<sha256[:2]>/<sha256>/page-<n>-dpi<d>.png`, not tracked in the database.
- **Retention / PII.** No database-level retention, TTL or PII-scrubbing policy is implemented;
  data persists until an explicit document delete or workspace teardown. The system is a
  single-workspace deployment (all authenticated users can read all documents) and logs redact
  secrets — see [`docs/SECURITY.md`](SECURITY.md) for the security posture and residual risks.
