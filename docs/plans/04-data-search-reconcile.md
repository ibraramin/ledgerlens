# Plan 4 — Data layer, hybrid search, reconciliation, exports, stats, jobs

- **Owner:** orchestrator · **Status:** draft (refine at session start) · **Est:** 4–5 h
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
