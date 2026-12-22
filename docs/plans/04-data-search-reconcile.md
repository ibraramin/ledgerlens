# Plan 4 — Data layer, hybrid search, reconciliation, exports, stats, jobs

- **Owner:** orchestrator · **Status:** DONE (2026-12-22; gate PASS 3/3, parallel panel R1/R2/R3/Q3 APPROVED after fixes) · **Est:** 4–5 h
- **North-star link:** brief Tasks 4 + 5 — DB for metadata/text/results/errors/history; keyword
  filtering + semantic search; background processing, failed-job reprocessing, cross-verification.
- **Spec refs:** FR-3.2/3.3, FR-4, FR-5, §6 schema, §9 API, §11 perf.

## Scope
- Alembic migrations to full §6 schema: `document_pages` (if not in P2), `document_chunks`,
  `invoice_records`, `line_items`, `reconciliations`, `batches`, `api_tokens` (table only),
  indexes (btree/GIN/HNSW/trigram), `documents.search_vector` generated column.
- Indexing stage: deterministic chunker (~400 tokens, overlap 60, page-aligned) → embeddings
  (fastembed ONNX, batched, cached) → `document_chunks` rows; lexical index (ParadeDB `pg_search`
  BM25 or fallback tsvector).
- Search (`/search`): keyword | semantic | hybrid (RRF k=60) + filters (all §FR-5) + snippet +
  score breakdown + matched page; optional `rerank=true` cross-encoder top-25; keyset pagination;
  `took_ms`; Redis stats cache.
- Reconcile: field comparison engine (normalized + tolerance + fuzzy names, line-item multiset
  matching) → `reconciliations` rows; `POST /reconciliations` (pair), `POST /reconciliations/auto`
  (match spreadsheets ↔ invoices by invoice number/supplier+total), `GET /reconciliations`;
  mismatches also create CROSS_DOC_MISMATCH findings on source doc.
- Exports: `POST /export` JSON/CSV/XLSX of filtered documents+records+findings (streaming CSV).
- Stats: `/stats/overview` (counts by status/type/review, queue depth, processing p50/p95, pages,
  finding counts by rule, top suppliers, daily volume) + `/stats/timeseries`; Redis-cached.
- Jobs/DLQ: `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/reprocess`, `POST /jobs/reprocess-failed`.
- Events/SSE: Redis pub/sub `doc-events`, `GET /events/stream` (auth later in P6; P4 dev-open ok
  until P6 adds token requirement), `GET /documents/{id}/pages/{n}/image` cached renders,
  `GET /documents/{id}/pages`, `GET /documents/{id}/text`.
- OpenAPI polish (tags, descriptions, examples); OpenAPI JSON exported to `docs/openapi.json`.
- Search quality smoke: labeled mini query set over synthetic docs (MRR keyword vs hybrid) to be
  expanded in P7.
- Tests: chunker, embeddings dim/shape, each search mode + filter combos, RRF ordering, reconcile
  match/mismatch cases incl. tolerance edges, export formats, stats, jobs, SSE smoke.

## DoD
`task-gate.sh`: `ruff + mypy + pytest -q`; `scripts/smoke_search.sh` (compose: upload 3 docs →
wait completed → hybrid search returns ranked hits with snippets; create reconciliation → 200 report;
export CSV non-empty; failed job reprocess works). Expected exit 0.

## Acceptance
- Keyword/semantic/hybrid all return correct ranked docs for seeded queries; filters provably
  applied; p95 search latency recorded (target < 300 ms on synthetic corpus).
- Reconciliation catches seeded perturbations and reports match/mismatch per field + line items.
- Reprocess-failed works from API; export opens in Excel/pandas; stats match DB counts.

## Refinements (as built)

- **Schema:** migration `b3c4d5e6f7a8` creates `batches`, `users`, `api_tokens` (tables only),
  `document_chunks` (generated `tsv`, HNSW cosine m=16/ef_construction=64, GIN tsv, conditional
  ParadeDB `USING paradedb (id, content)` BM25), `reconciliations` (plus source/target record
  indexes), adds `documents.{batch_id,uploaded_by,language,search_vector}` (generated from
  `metadata->>'search_text'`, GIN indexed), trigram GIN indexes on normalized supplier/invoice
  number, review/currency indexes, `pg_trgm`, `vector`; `users` is required FK parent for
  `api_tokens` (full §6 schema). `alembic check` ignores the BM25 index (not representable in
  autogenerate) and is clean.
- **Indexing:** page-aligned whitespace-token chunks (~400/60, `chunk-v1`), fastembed
  `google/embeddinggemma-300m` 768d via `passage_embed`/`query_embed`, batched + cached in
  `processed_cache` per content sha, existing chunk reuse, hash-768 fallback when model files are
  absent, and `document_chunks.embedding_model` filters semantic comparisons by model. Indexing
  runs after extraction/validation persistence; `document.indexed` event + doc metadata
  `indexing` summary. `documents.search_vector` search_text includes canonical fields + line items
  and is refreshed on manual corrections.
- **Search:** keyword mode merges chunk BM25 (or tsvector fallback) with a document-level
  `documents.search_vector` leg so PATCH-corrected values absent from page text are findable;
  semantic uses pgvector `<=>` with typed vector binds + `hnsw.ef_search`; hybrid is document-level
  RRF (k=60); optional cross-encoder top-25 rerank; snippets are plain text centered on the
  earliest query term; `score_breakdown` exposes all four signals; `degraded` flags fallback
  providers/lexical backend. Non-reranked pagination uses score+doc keyset cursors; reranked
  pagination uses rank cursors (cross-encoder vs base score scales differ); both cursor types are
  bound to a hash of query/mode/rerank/filters and reject mismatches with 422 `INVALID_CURSOR`.
  `total` counts ranked documents within the configured per-leg candidate cap (500 default).
- **Reconciliation:** fields compared: invoice_number, invoice_date, due_date, supplier_name
  (fuzzy canonical/trigram), customer_name, currency, subtotal/tax/total (abs 0.02/rel 0.1%
  symmetric tolerance); line items matched greedily by description similarity + numeric closeness
  with multiset pair/unmatched reporting. Status: `matched` (zero mismatches), `partial` (some
  matched units + mismatches), `mismatched` (zero matches). Same source/target/record pair replaces
  prior row; revalidation of source populates `CROSS_DOC_MISMATCH` (field and line-item detail)
  only on source; auto-match scans completed spreadsheet records ↔ non-spreadsheet invoice records
  by normalized invoice number, or canonical supplier + total tolerance, with deterministic
  tie-breaks; batch filter optional; optional batch id reused when source/target share it.
- **Exports:** flat CSV (streaming, bounded per-doc queries) / XLSX (openpyxl write_only) with
  shared 26-column header; JSON nested documents→records→findings; spreadsheet-formula-leading
  string cells prefixed `'` in CSV/XLSX (numbers stay numeric); invalid format 422.
- **Stats/cache:** overview fields (status/type/review, review count, pages, OCR pages, queue
  depth/job statuses, processing p50/p95, open findings by rule/severity, top suppliers, 14-day
  volume) + timeseries (1–90 days filled); Redis cache TTL configurable (`LL_STATS_CACHE_TTL_S`,
  0 disables); cache failures degrade to DB.
- **Jobs:** reprocessing creates a new `reprocess` job/resets doc; failed job requirement for
  single retry (`409 JOB_NOT_FAILED`); bulk retries one per failed document; broker outage leaves
  job queued (stale-claim recovery remains P6).
- **SSE/pages:** `GET /events/stream` emits `connected` then Redis pub/sub messages filtered by
  optional `document_id`; event types sanitized to `[A-Za-z0-9_.-]`; heartbeat comments; nginx
  disables buffering; `GET /pages` metadata, `/text` full text, `/pages/{n}/image` renders
  PDF/PNG image frames on demand with disk cache (`renders/<sha>/page-N-dpiD.png`, DPI clamp 200)
  and returns 409 for spreadsheets.
- **OpenAPI:** custom `app.openapi` documents shared `ErrorEnvelope` for 422/default across all
  operations, export response declares CSV/XLSX/JSON content, and search/export/reconcile examples
  are emitted; `docs/openapi.json` generated by `scripts/export_openapi.py` and guarded by
  `tests/test_openapi.py` (freshness + contract).
- **Smoke/evidence:** `scripts/smoke_search.sh` (fastembed mount when available else hash/lexical;
  clean compose, 3 docs, SSE connected, hybrid+rerank+snippet, `search_eval_mini.py` MRR/latency,
  reconciliation + source `CROSS_DOC_MISMATCH`, CSV export, stats, simulated transient failure →
  single retry completes); `eval/search_mini.json`; `docs/evidence/p4/VERIFICATION.md`.
- **Review hardening:** round 1 R1/R2 each `CHANGES_REQUESTED` → fixed reranked pagination cursor
  (rank cursor + context binding; 30-doc boundary test), canonical-field keyword leg (PATCH
  corrected supplier test), spreadsheet formula neutralization (CSV/XLSX test), OpenAPI export
  content/error envelope/examples + freshness test, SSE event-type sanitization, ExportIn status
  literal, invalid-vector failure flag, description-diff condition cleanup. Final gate
  `gate-20261222-231520.log` 236 tests; docs updated. Final panel: R1 APPROVED, R2 APPROVED,
  fresh R3 reviewer APPROVED, fresh Q3 requirements-reviewer APPROVED after re-running the
  supplementary format/extract smokes on final code (`p4-smoke-formats-final.log`,
  `p4-smoke-extract-final.log`) to close the evidence-staleness finding.
