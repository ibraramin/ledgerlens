# P4 verification evidence (data/search/reconcile/exports/stats/jobs/SSE)

- **Date:** 2026-12-22 · **Hardware:** 16 vCPU, 14 GB RAM, RTX 3050 Laptop (4 GB) · Python 3.12.14
- **Plan:** `docs/plans/04-data-search-reconcile.md` · **Spec:** FR-3.2/3.3, FR-4, FR-5, §6, §9, §11
- **No UI/visual change in P4** — the P5 frontend has not landed; evidence is API JSON, tests,
  gate/smoke logs and measured search latency (screenshot gate not triggered).

## DoD gate (3 commands, all exit 0)

Command:
`bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/smoke_search.sh" "bash scripts/alembic_check.sh"`

Final log: `/var/tmp/opencode/gates/gate-20261222-231520.log` (all three steps `--- PASS`; `task-gate.sh`
console copy `/var/tmp/opencode/p4-gate-round2-console.log` ends `GATE PASSED (3 command(s))`).
Round-1 log (before R1/R2 fixes): `gate-20261222-225804.log`.

| Step | Command | Observed (final run) |
|---|---|---|
| 1 | `bash scripts/api_checks.sh` | ruff: All checks passed; mypy: Success, no issues in **53** files; pytest: **236 passed** in 46.6 s |
| 2 | `bash scripts/smoke_search.sh` (clean compose; fastembed mounted) | `SMOKE-SEARCH OK` — `embedding_model=google/embeddinggemma-300m`, export CSV 4 lines, failed job retried to completion |
| 3 | `bash scripts/alembic_check.sh` | `alembic upgrade head` no-op at `b3c4d5e6f7a8`; `alembic check` → `No new upgrade operations detected.` |

Supplementary regression (re-run on the final code after the final gate):
- `bash scripts/smoke_formats.sh` → `SMOKE-FORMATS OK` (`/var/tmp/opencode/p4-smoke-formats-final.log`,
  run 2026-12-22T23:21+06:00)
- `bash scripts/smoke_extract.sh` → `SMOKE-EXTRACT OK` (`/var/tmp/opencode/p4-smoke-extract-final.log`,
  extract-smoke 2026-12-22T17:23:16Z; digital 259 ms processing, scanned hybrid 16,605 ms incl.
  14,251 ms Qwen GPU LLM)
- Compose stack is left down after the gate/smokes; host llama-server stopped by the extract smoke.

## What shipped / claim → evidence

| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| Full P4 schema migration | `apps/api/migrations/versions/b3c4d5e6f7a8_plan4_data_search_reconcile.py`; `scripts/alembic_check.sh` | creates `document_chunks`, `batches`, `reconciliations`, `users`, `api_tokens`; adds `documents.{batch_id,uploaded_by,language,search_vector}` + generated column, GIN/HNSW/trigram/BM25 indexes, `pg_trgm`; `alembic check` clean |
| Document chunking + embeddings + lexical index | `pipeline/indexing.py`, `ai/embeddings.py`; `tests/test_indexing_search.py`; smoke log | deterministic page-aligned chunks (400 tokens, 60 overlap); `document_chunks` rows have 768-d vectors; smoke stored `google/embeddinggemma-300m`; hash fallback tested; `documents.search_vector` matches `acme` after upload |
| Search modes, RRF, filters, pagination, rerank | `pipeline/search.py`, `pipeline/search_filters.py`, `api/routes/search.py`; `tests/test_search_api.py` (5 tests), `tests/test_indexing_search.py` (RRF/cursor); smoke | keyword BM25 + canonical-field leg + semantic pgvector + hybrid RRF top docs asserted; snippets + matched page + `score_breakdown {bm25,vector,rrf,rerank}`; filters supplier/currency/date/total/doc_type/batch/status/needs_review/rule/has_findings; keyset cursor pages all docs; rerank top-K; reranked pagination uses context-bound rank cursor (30-doc regression crossing top-25 boundary, no leaks/dupes); cursor bound to query/mode/filters; invalid/mismatched cursor 422 |
| Search quality + latency | `eval/search_mini.json`, `scripts/search_eval_mini.py`, `/var/tmp/opencode/p4-search-quality.log` | labeled mini set (3 queries): **MRR keyword 1.0, hybrid 1.0**; warm server p95: keyword **22.83 ms**, semantic **30.20 ms**, hybrid **63.04 ms** (target <300 ms); first rerank request includes lazy `bge-reranker-base` load (≈12.2 s once) |
| Canonical-field keyword search | `_canonical_search_candidates` over `documents.search_vector`; `tests/test_search_api.py::test_keyword_and_hybrid_search_include_corrected_canonical_fields` | after PATCHing supplier to `Contoso Holdings` (absent from page text), keyword + hybrid `/search` return the doc with corrected snippet |
| Reconciliation + CROSS_DOC_MISMATCH | `pipeline/reconcile.py`, `validation_service.load_reconciliation_mismatches`, `api/routes/reconciliations.py`; `tests/test_reconciliations_api.py` (4 tests); smoke | pair report per field + line-item multiset; tolerance/fuzzy/tolerance-edge tests; seeded total perturbation → `partial`, `CROSS_DOC_MISMATCH` open on source only; auto-match by invoice number and supplier+total; re-run replaces row; correcting + reconciling again auto-resolves finding |
| Exports JSON/CSV/XLSX | `api/routes/exports.py`; `tests/test_exports_stats_jobs_events.py` (2 export tests); smoke | CSV streaming header + filtered rows, XLSX opens via openpyxl (header + records), JSON nested docs/records/findings; sheet filter applied; invalid format 422; formula-leading cells (`=`, `+`, `-`, `@`, tab/CR) prefixed with `'` in CSV/XLSX (numbers stay numeric) |
| Stats overview/timeseries + cache | `api/routes/stats.py`, `cache.py`; tests + smoke | counts match DB (3 docs, 2 completed/1 failed, 2 invoice, pages 2, queue 0, findings by rule, top suppliers, daily volume); timeseries 7 days filled; second call with TTL=60 served from Redis without recomputation |
| Jobs/DLQ APIs | `api/routes/jobs.py`; tests (2) + smoke | list/detail filters; single failed job retry returns 202 + new `reprocess` job; bulk requeue one per failed doc; simulated transient failure reprocessed to `completed`/`succeeded` in tests and smoke; 409 `JOB_NOT_FAILED` |
| Pages/text/image + SSE | `api/routes/content.py`, `api/routes/events.py`; tests + smoke | page list metadata, full text; PDF/image rendered PNG cached on disk (`X-Render-Cache: hit`), spreadsheet 409; SSE `event: connected` (and filtered `document_id`) through TestClient and curl; event type sanitized; nginx buffering disabled for stream |
| Batches | upload `batch_name` reuse/create; `tests/test_search_api.py`; smoke | three uploads share one batch id; batch filter returns exactly those docs |
| OpenAPI polish/export | `main.py` tags/description/custom error-envelope schema; `scripts/export_openapi.py`; `docs/openapi.json`; `tests/test_openapi.py` | generated 103 KB OpenAPI 3.1; export declares csv/xlsx/json + ErrorEnvelope 422/default; search/export/reconcile examples; freshness test compares artifact to runtime schema and checks all operations have error envelope |
| Holds honored | `git remote -v` empty; `git ls-files` grep for `eval/data/`, `.env`, `*.gguf`, `*.onnx`, `models/` | no remote, no datasets/secrets/models tracked |

## New tests (236 total, +28 vs P3's 208)

- `tests/test_indexing_search.py` (11): chunker page-alignment/overlap, search text, hash 768-d
  normalization, cached fastembed provider/reranker (skipped if cache absent), lexical rerank/snippet,
  query sanitization, RRF ordering, score/rank cursor round-trip/context binding.
- `tests/test_search_api.py` (5): indexing + search_vector + pages/text/image cache; keyword/semantic/
  hybrid/rerank + filter matrix + keyset pagination; findings/review-state filters; canonical-field
  search after correction; reranked pagination across the top-25 boundary (30 seeded docs, no
  leaks/dupes) + cursor/query mismatch 422.
- `tests/test_reconciliations_api.py` (4): mismatch report + source-only CROSS_DOC_MISMATCH +
  auto-resolve; auto-match by number; auto-match supplier+total; tolerance/fuzzy/line-item multiset.
- `tests/test_exports_stats_jobs_events.py` (7): CSV/XLSX/JSON exports; spreadsheet formula
  neutralization; stats/cache; failed-job bulk retry success; single failed job retry; image vs
  spreadsheet page image; SSE connected event.
- `tests/test_openapi.py` (1): artifact freshness vs runtime schema, export content types, shared
  error envelope on 422/default, examples present.

## Residuals / follow-ups (tracked, non-blocking)

- Rerank first call in a fresh API process loads `bge-reranker-base` (≈12 s on this host); warm p95 is
  well under target. Could warm models at startup or move rerank to a worker later.
- Re-running reconciliation replaces only the same document/record pair; correcting a document does
  not automatically recompute existing reconciliations until `POST /reconciliations` is called again.
- `CROSS_DOC_MISMATCH` is generated only on the source document per plan wording.
- Search `total` is the ranked-document count within the per-leg candidate cap
  (`LL_SEARCH_CANDIDATE_LIMIT`, default 500 chunks/leg), not an unbounded count; documented top-k
  semantics for 1k-page scale, revisit pagination counts in P6 if needed.
- Line-item multiset matching is greedy by best description/numeric score, not globally optimal
  assignment; deterministic and adequate for seeded perturbations.
- Auto-match allows multiple spreadsheet records to point at the same invoice record (useful for
  duplicate analysis); confirm target-consumption policy if product needs one-to-one matching.
- Full auth/rate limiting/`api_tokens` CRUD remain P6; P4 ships the tables only.
- P2/P3 residuals unchanged: orphan upload blobs, stale PROCESSING claim recovery, broker-outage
  reprocess leaving doc queued, unbounded deterministic numeric quantize on pathological strings.

## Review panel

- **Round 1 (base worktree before fixes):** R1 reviewer `CHANGES_REQUESTED` (2 blocking: reranked
  pagination score-scale cursor duplicates/drops across top-25 boundary; keyword search omitted the
  canonical `documents.search_vector` leg), R2 reviewer `CHANGES_REQUESTED` (3 blocking: CSV/XLSX
  spreadsheet formula injection; same reranked pagination bug; OpenAPI misdescribed export media
  types/default 422 envelope and lacked examples/freshness test), Q1 requirements `APPROVED`,
  Q2 requirements `APPROVED` (non-blocking notes only).
- **Fixes (round 2):** context-bound rank cursor for reranked pages + 30-doc boundary regression;
  canonical document-level keyword leg + PATCH-corrected supplier regression; spreadsheet formula
  neutralization (CSV/XLSX); custom OpenAPI error-envelope/export content/examples + freshness test;
  SSE event-type sanitization; minor cleanups. Final gate `gate-20261222-231520.log` — ruff/mypy
  clean, **236 passed**, `SMOKE-SEARCH OK`, alembic clean.
- **Re-review / fresh confirmation:** R1 `APPROVED`, R2 `APPROVED`, fresh R3 reviewer `APPROVED`,
  fresh Q3 requirements `CHANGES_REQUESTED` only on stale supplementary-log label → both smokes
  re-run on final code (`p4-smoke-formats-final.log`, `p4-smoke-extract-final.log`) → Q3 `APPROVED`.
  Zero unresolved blocking findings.
- **Tracked non-blocking notes:** rank cursor is position-based under concurrent corpus writes;
  canonical keyword leg uses `ts_rank_cd` mixed with BM25 scores in one list; `total` limited by
  candidate cap; reranker first-call load; formula test covers `=` payloads; SSE delivery beyond
  `connected` not asserted (delivery wiring is job/worker `publish_event` + pub/sub code); some
  suggestion-level contract consistency notes (jobs status filter literal, 200 vs 202 bulk retry,
  XLSX in-memory build).
