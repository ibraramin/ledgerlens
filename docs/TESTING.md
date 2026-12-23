# Testing — LedgerLens

Every quality claim below is backed by a runnable command; performance/evaluation numbers live in
`docs/EVALUATION.md` and `docs/BENCHMARKS.md` with committed artifacts.

## Quick commands

| Scope | Command | Notes |
|---|---|---|
| Backend lint + types + tests | `bash scripts/api_checks.sh` | Starts db+redis, runs `ruff check .`, `mypy ledgerlens`, `pytest -q`, then cleans up |
| Web typecheck + unit/build | `bash scripts/web_checks.sh` | `tsc --noEmit`, Vitest, live + demo Vite builds |
| Live + demo Playwright E2E | `bash scripts/e2e.sh` | Screenshot gate; 24 screenshots under `/var/tmp/opencode/shots/` |
| Auth smoke | `bash scripts/auth_smoke.sh` | 401 matrix, login/refresh rotation, API token lifecycle, rate limit, metrics gating |
| Benchmarks | `bash scripts/bench.sh` | API p95, 1,000-page runs (3 reps), OCR (3 warm reps), 200-doc batch; renders `docs/BENCHMARKS.md` |
| Alembic drift | `bash scripts/alembic_check.sh` | `upgrade head` + `alembic check` |
| Eval smoke | `bash scripts/eval.sh --suite smoke` | Generated 16-doc mini-corpus, no LLM; writes report under `/var/tmp/opencode/p7-eval/` |
| Full evaluation | `bash scripts/eval.sh --suite all --llm` | Full deterministic pass + hybrid sample, search eval, charts; writes `eval/reports/eval-latest.json` and renders `docs/EVALUATION.md` |

Run the full gate with:

```bash
bash scripts/gates/task-gate.sh \
  "bash scripts/api_checks.sh" \
  "bash scripts/web_checks.sh" \
  "bash scripts/e2e.sh" \
  "bash scripts/auth_smoke.sh" \
  "bash scripts/bench.sh" \
  "bash scripts/alembic_check.sh" \
  "bash scripts/eval.sh --suite smoke" \
  "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md"
```

## Backend test suites (`apps/api/tests`)

- **Pipeline/ingestion:** `test_pdf`, `test_text_extraction`, `test_ocr`, `test_images`,
  `test_tabular`, `test_classify`, `test_dedupe`, `test_format_matrix`, `test_api_documents`,
  `test_plan5_seams` — parsing, OCR fallback/preprocessing, spreadsheets/CSV, hostile corpus,
  upload/dedupe/delete/filter seams.
- **Extraction/validation:** `test_deterministic`, `test_fuse`, `test_validate`,
  `test_prompting`, `test_llm`, `test_corrections_api` — label extraction, evidence gate, fusion
  truth table, all 18 validation rules, prompt construction, correction versions/approval,
  history/reprocess, prompt-injection defense.
- **Search/data/reconcile:** `test_indexing_search`, `test_search_api`,
  `test_reconciliations_api`, `test_exports_stats_jobs_events` — chunking/embeddings, BM25/pgvector
  RRF/rerank/cursors/filters, reconciliation + auto-match, exports, stats, jobs, SSE.
- **Security/reliability/observability:** `test_security_auth`, `test_security_hardening`,
  `test_security_observability`, `test_security_reliability` — JWT/refresh/API tokens/scopes,
  rate limits, headers/gzip/CORS, stale-claim reaper, orphan GC lock, retries, LLM queue fallback,
  metrics/redaction.
- **Contract:** `test_openapi` — OpenAPI snapshot freshness + error/export/search contract.
- **Evaluation harness (Plan 7):** `test_eval_metrics` (normalization, line-item F1, hallucination,
  validation detection/FPR, reconciliation confusion, aggregation), `test_eval_corpus` (synthetic
  determinism/counts/10 layouts/pairs/injection/edge, public adapter uniqueness + ADR-0005
  exclusions, fixed 180-doc hybrid sample, report merge + docs drift check),
  `test_plan7_eval_fixes` (OCR daemon fallback, LLM queue `allow_join_result`, tabular label
  synonyms, untrusted-line injection redaction), `test_eval_harness` (timing utilities, report
  seed propagation). **315 backend tests** at P7 close (286 before P7).

Unit/integration tests use the `ledgerlens_test` database on the compose Postgres (`:5433`) and
Redis (`:6380`), with Celery eager mode, `LL_AUTH_DISABLED=true`, `LL_EXTRACTION_MODE=never`,
`LL_EMBEDDINGS_PROVIDER=hash`, `LL_RERANKER_PROVIDER=lexical` only inside `tests/conftest.py`.
Production defaults stay secure-by-default and require real generated secrets in gitignored
`deploy/.env`.

## Web tests (`apps/web`)

Vitest + Testing Library covers formatting/domain helpers, query/session/auth/token stores, SSE
client, pages/components, and the static demo API/validator. Playwright live spec exercises real
login, upload, review, corrections, search, reconcile, jobs, API token create/revoke, and
authenticated PDF viewing; demo spec exercises the offline snapshot build. See
`docs/evidence/p6/VERIFICATION.md` and `docs/evidence/p5/VERIFICATION.md` for the latest captured
counts/screenshots and `docs/evidence/p7/VERIFICATION.md` for the Plan 7 gate.

## Evaluation-specific checks

- `eval/harness` unit tests cover metric formulas without a database (`test_eval_metrics.py`).
- `test_eval_corpus.py` verifies the generator is deterministic, produces ≥150 core invoices across
  ≥10 layouts, 30 pairs with 12 perturbed negatives, all 5 injection docs in the hybrid sample,
  unique public adapter IDs, and ADR-0005 field-coverage exclusions.
- Full evaluation uses `scripts/lib/ensure_env.sh` for generated auth secrets and creates a
  short-lived local API token; it runs in an isolated `ledgerlens-eval` compose project with
  rate limits disabled for harness throughput. Raw public data and generated synthetic output stay
  under gitignored `eval/data/`.

## CI

The smoke command `bash scripts/eval.sh --suite smoke` is CI-ready and completes in under two
minutes once images are built. The GitHub Actions workflow (backend/web/E2E/eval-smoke jobs) is
wired with the public repository in Plan 8 (there is no remote yet in Plan 7).
