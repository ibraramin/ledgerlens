# ADR-0003 — Storage, search & hybrid retrieval

**Status:** accepted (2026-12-22) · **Owner:** orchestrator

## Context
Brief Task 5: store metadata, extracted text, structured results, validation errors, processing
history; keyword filtering + semantic search. Scale target ~1,000-page batches, thousands of docs.

## Decision
- **One Postgres** (ParadeDB image: `pg_search` BM25 index + `pgvector` HNSW) for relational,
  full-text, vector and JSONB data. No separate vector DB.
- **Chunking:** ~350–500 token chunks with overlap, page-aligned, deterministic; chunk rows in
  `document_chunks` with `embedding vector(768)` (or 384 if bge-small fallback) + `tsv` fallback column.
- **Keyword leg:** BM25 via `pg_search` (`@@@`/`pdb.score`); fallback `websearch_to_tsquery` + ts_rank.
- **Semantic leg:** pgvector HNSW cosine (`m=16`, `ef_construction=64`, `ef_search` tunable 64–128).
- **Hybrid:** Reciprocal Rank Fusion (k=60) over both ranked lists with identical SQL filters
  applied before ranking; optional cross-encoder rerank of top 25 (`rerank=true`).
- **Filters** are SQL on `invoice_records`/`documents` (supplier, currency, invoice_date range,
  total range, status, review state, doc_type, batch, rule code) joined into both legs.
- **Rows** returned per document (best chunk/score), keyset pagination; response carries
  `score_breakdown {bm25, vector, rrf, rerank}` + snippet + matched page.
- **Structured results:** `extraction_versions` (jsonb, immutable) + normalized `invoice_records` /
  `line_items` for filters/analytics/duplicates (money `numeric(18,2)`); current version pointer.

## Alternatives considered
- Plain `pgvector/pgvector:pg17` + tsvector: known limitation — ts_rank is not BM25; only fallback.
- Qdrant/Weaviate: second datastore + ops overhead, no gain at this scale. Rejected.
- sqlite-vec: toy. Rejected.

## Consequences / risks
- ParadeDB image pull size; pinned at P1 to `paradedb/paradedb:0.28.3-pg19` (Postgres 19 + pg_search
  0.28.3 + pgvector 0.8.7); fallback path needs only the lexical SQL adapter swapped
  (SearchAdapter abstraction).
- Embedding dim tied to model → store dim in config; re-embed migration documented in EVALUATION.
