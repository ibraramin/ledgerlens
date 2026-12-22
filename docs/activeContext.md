# Active Context (rolling memory)

## Current task
**P4 data layer/search/reconcile/exports/stats/jobs/SSE DONE** — final gate PASS (3/3: **236 tests**,
ruff/mypy clean, `SMOKE-SEARCH OK`, alembic clean at
`/var/tmp/opencode/gates/gate-20261222-231520.log`); review fixes landed and panel R1/R2/R3
APPROVED after Q3 evidence-label fix. **P5 frontend next.**

## Project
- Repo: `/home/shafin/projects/ledgerlens` (main) · Brief: `docs/brief/Ai Engineer Task 1.3.pdf`
- Deadline: **2026-12-27** · North star: `docs/NORTH-STAR.md` · Spec: `docs/specs/001-ledgerlens.md`
- Master roadmap: `docs/plans/00-master-roadmap.md` · Completed plan: `docs/plans/04-data-search-reconcile.md`
  · Next plan: `docs/plans/05-frontend.md`

## Recent decisions (latest first)
- 2026-12-22 (P4): Migration `b3c4d5e6f7a8`: `document_chunks` (768d pgvector HNSW m16/ef64, generated
  tsv GIN, ParadeDB `USING paradedb (id,content)` BM25), `batches`, `reconciliations` (+ source/target
  record indexes), `users`/`api_tokens` tables only, `documents.{batch_id,uploaded_by,language,
  search_vector}` generated from `metadata->>'search_text'` + GIN, trigram/currency/status indexes.
- 2026-12-22 (P4): Indexing stage (`pipeline/indexing.py`): page-aligned `chunk-v1` (~400 tokens,
  60 overlap), fastembed `google/embeddinggemma-300m` 768d batched/cached (hash fallback when models
  absent), `document.indexed` event + metadata; smoke used real fastembed (mount override).
- 2026-12-22 (P4): Search (`GET /search`): keyword merges chunk BM25/tsvector + canonical
  `documents.search_vector` leg; semantic pgvector cosine; hybrid document-level RRF k=60; optional
  top-25 cross-encoder rerank; snippets + page + breakdown; all FR-5 filters; score cursors for
  non-rerank, context-bound rank cursors for rerank; cursor bound to q/mode/rerank/filters.
- 2026-12-22 (P4): Reconciliation (`POST /reconciliations`, `/auto`, `GET`): tolerance/fuzzy fields
  + greedy line-item multiset; `matched|partial|mismatched`; same pair replaces prior row; source
  `CROSS_DOC_MISMATCH` findings via `validation_service`; auto spreadsheet↔invoice by number or
  canonical supplier+total; batch optional/inherited.
- 2026-12-22 (P4): Exports (`POST /export`): JSON nested, streaming CSV, XLSX; formula-leading string
  cells prefixed `'`; numeric cells stay numeric. Stats overview/timeseries Redis-cached (TTL 0
  disables). Jobs list/detail + single/bulk failed reprocess; simulated transient retry succeeds.
  SSE `event: connected` + pub/sub with document filter; page/text/image endpoints with disk cache.
- 2026-12-22 (P4): OpenAPI custom schema adds shared `ErrorEnvelope` to default/422, export
  csv/xlsx/json content, examples; `docs/openapi.json` exported + freshness test. `scripts/smoke_search.sh`,
  `eval/search_mini.json`, `scripts/search_eval_mini.py`; MRR keyword/hybrid 1.0; warm p95
  keyword 22.8 ms / semantic 30.2 ms / hybrid 63.0 ms.
- 2026-12-22 (P4 review): R1/R2 blockers fixed — reranked pagination rank cursor (30-doc test),
  canonical-field keyword leg (PATCH test), spreadsheet formula neutralization, OpenAPI export/error
  envelope/examples + freshness test; SSE event-type sanitization; remaining notes tracked below.
- 2026-12-22 (P3/P2/P1): see `state/session-state.json` decisions (LLM tier/fusion/validation,
  ingestion/OCR/tabular, walking skeleton, schema/dedupe, ADRs 0001-0005).

## In progress
- None — P4 closed; compose stack and llama-server are DOWN/stopped. Final commit for P4 close at tip.

## Next (in order)
1. **P5 frontend** (`docs/plans/05-frontend.md`) in a fresh session: full product UI — login (P6
   backend stub), dashboard, upload + SSE progress, documents list/detail (PDF.js/image viewer + bbox
   evidence, editing, findings resolve/ignore, line items, history, reprocess, reconcile, export),
   review queue, search (keyword/semantic/hybrid toggle, filters, snippets), reconcile diff, jobs/DLQ,
   settings/tokens/system info, demo snapshot mode + Playwright screenshots.
2. P6 security/reliability/perf (auth/JWT/tokens/rate limits, stale-claim recovery, orphan GC,
   dedicated worker-llm queue, residual fixes); P7 eval (Qwen accuracy + validation detection/FPR +
   reconciliation metrics + expanded search MRR); P8 delivery.
3. Pending founder confirmations: north-star draft, repo name `ibraramin/ledgerlens`, walkthrough
   recording method, optional hosted backend (P8).

## Blockers / holds
- None blocking P5. Holds: no GitHub push until P8; never commit datasets/secrets/models; one plan
  per session.
- P4 residuals tracked (non-blocking): first rerank request loads `bge-reranker-base` (~12 s); rank
  cursor is position-based under concurrent writes; canonical keyword leg score scale mixes BM25 and
  ts_rank; search `total` limited by candidate cap (500/leg); correction doesn't auto-recompute
  existing reconciliations; greedy line-item assignment; auto-match allows target reuse; broker
  outage reprocess leaves doc queued (P6); P2/P3 residuals unchanged (orphan blobs, stale PROCESSING
  claims, unbounded deterministic numeric quantize).
- Supplementary regression on final code: `p4-smoke-formats-final.log` + `p4-smoke-extract-final.log`
  both OK.
