# P6 verification evidence — Security, reliability & performance hardening

- **Date:** 2026-12-23 · **Hardware:** 16 logical CPUs, 14 GB RAM, RTX 3050 Laptop (4 GB), Linux
- **Plan:** `docs/plans/06-security-reliability-perf.md` (refined + approved at session start `d90d9d9`)
- **Spec refs:** FR-4.6, §10 security, §11 perf/reliability, §12 security tests · ADR-0001/0004
- **Commits:** `d90d9d9` plan → `893d8ff` auth/rate-limit/metrics/logs/hardening →
  `74b0e50` reliability (reaper/GC/retries/LLM queue/DB pool) → `d06ed67` web real auth + tokens UI +
  assets → `97e781f` auth smoke + bench harness + SECURITY.md + CHANGELOG → this close commit
- **Frontend doc:** `docs/SECURITY.md` (auth model, tokens, rate limits, hardening, prompt-injection
  defense + AI disclosure, residual risks)

## DoD gate (5 commands, all exit 0)

Command:
`bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh" "bash scripts/e2e.sh" "bash scripts/auth_smoke.sh" "bash scripts/bench.sh"`

Final log: `/var/tmp/opencode/gates/gate-20261223-171111.log` — ends `--- PASS [5/5]`; console line
`GATE PASSED (5 command(s))` (stdout, not inside log).

| Step | Command | Observed (final run) |
|---|---|---|
| 1 | `bash scripts/api_checks.sh` | ruff `All checks passed!`; mypy `Success: no issues found in 67 source files`; pytest **278 passed** (39.53 s) incl. 36 new security/reliability/hardening tests; OpenAPI freshness green |
| 2 | `bash scripts/web_checks.sh` | `tsc --noEmit` clean; Vitest **26 files / 325 tests passed** (16 new: session, client/asset auth, SSE parser+reconnect, TokensCard); `vite build` (live) + `VITE_DEMO=true vite build` OK |
| 3 | `bash scripts/e2e.sh` | live Playwright **10 passed** (22.6 s) on clean compose with real JWT login + token create/revoke; demo Playwright **1 passed** (14.9 s); **24 screenshots** in `/var/tmp/opencode/shots/p6/`; logs `/var/tmp/opencode/p6-e2e-live.log` + `/var/tmp/opencode/p6-e2e-demo.log` |
| 4 | `bash scripts/auth_smoke.sh` | fresh auth-enabled compose: public probes + 401 matrix (9 endpoints incl. SSE/docs/openapi/metrics) → invalid login 401 → login JWT → refresh rotation + replay 401 → API token create (plaintext once)/list metadata/upload/search → `/metrics` 401/200 + no token/password leak → login bucket 429 + `Retry-After` → revoke token 401 → logout access+refresh 401 → `AUTH-SMOKE OK` |
| 5 | `bash scripts/bench.sh` | writes `eval/reports/perf-20261223-171452.json`; renders + `--check` verifies `docs/BENCHMARKS.md` → `BENCH OK` |

## Claim → evidence

| Claim | Evidence (code / test / artifact) | Observed |
|---|---|---|
| Auth endpoints + argon2id + JWT rotation + logout revocation | `ledgerlens/security/{passwords,tokens,auth,seed}.py`, `api/routes/auth.py`, `tests/test_security_auth.py` (10 tests); auth smoke | argon2id hashes; access 15 min / refresh 7 d; replay of rotated refresh → 401; logout revokes access jti + refresh jti → 401; reuse after logout rejected |
| All data endpoints auth-gated; public allowlist only | `main.py` router dependencies + docs guard; `test_unauthenticated_matrix_is_401_envelope` (28 method/path pairs, envelope + `WWW-Authenticate: Bearer` + request_id), `test_public_endpoints_stay_open_when_auth_enabled`; auth smoke 401 matrix | every protected route 401 `UNAUTHENTICATED`; `/health`, `/ready`, `/system/info`, login/refresh open; `/docs`, `/openapi.json`, `/metrics` 401 |
| API tokens (create/list/revoke, SHA-256, shown once, ownership, expiry) | `api/routes/tokens.py`, `test_api_token_lifecycle_and_hashing`, `test_api_token_validation_expiry_and_ownership`; auth smoke | plaintext `ll_…` only in create response; DB stores sha256 + prefix; list omits token/hash; revoked/expired → 401; other user's token id → 404; revoke idempotent |
| Rate limits (login 10, upload 20, default 120/min) with 429 + Retry-After, fail-open | `rate_limit.py` Lua sliding window + `main.py` middleware; `test_rate_limit_default_bucket_429_and_retry_after`, `test_rate_limit_login_and_upload_buckets`, `test_rate_limit_fails_open_when_redis_unreachable`; auth smoke | 4th default request 429 with envelope + `Retry-After ≥ 1` + `X-RateLimit-*`; login/upload buckets isolated by identity; Redis unreachable → requests allowed with warning |
| Upload hardening (path traversal, oversize, too many files, hostile corpus) | `test_path_traversal_and_windows_filenames_are_sanitized` (storage key = `blobs/<sha2>/<sha256>.pdf`, resolved path inside storage root, filename `evil.pdf`), `test_too_many_files_rejected_before_side_effects` (400 `TOO_MANY_FILES`), `test_oversize_upload_rejected_and_no_orphan_blob` (413 `FILE_TOO_LARGE`, zero blobs), existing `test_hostile_corpus_fails_with_structured_codes` (11 hostile fixtures → structured failed docs/jobs, worker survives) | all pass; no files written outside content-addressed storage; no partial rows/blobs on rejection |
| Prompt-injection defense + malicious LLM evidence gate | `test_prompt_injection_document_cannot_steer_pipeline` (real PDF with injected instruction + mocked LLM proposing `EVIL CORP`/999999 with unresolvable refs) asserts deterministic `ACME SUPPLIES LTD`/`1320.0` kept, `llm:… rejected` warnings, exactly one fenced `<<<UNTRUSTED_DOCUMENT>>>` block, system prompt says ignore instructions; `test_prompting.py` / `test_fuse.py` existing | injected values rejected; fencing intact; document completed; job succeeded |
| Security headers + CORS allowlist | `main.py` request_context headers; `deploy/nginx.conf` CSP + headers + `connect-src 'self' blob:`; `test_api_security_headers_and_cors_allowlist` | `nosniff`, `X-Frame-Options: DENY`, referrer-policy, `no-store`; allowed origin echoed, unknown origin no CORS header |
| Structured logs + redaction + request_id | `observability/logging_config.py`; `test_redact_processor_scrubs_keys_and_token_patterns`, `test_json_request_log_has_request_id_and_no_bearer`, `test_structured_logger_redacts_stdio` | `Bearer super.secret.token.value` absent from JSON logs; request line has `request_id`, method, path, status, duration_ms; password/token fields `[REDACTED]` |
| Metrics | `observability/metrics.py` + `health.py /metrics` (`require_metrics_access`); `test_metrics_endpoint_open_when_auth_disabled`, `test_metrics_requires_metrics_token_or_principal`, `test_ocr_pages_metric_increments`; auth smoke | `/metrics` 401 unauth; `LL_METRICS_TOKEN` or JWT/API token → 200; exposes request count/histogram, jobs/documents gauges, OCR pages, LLM, stage durations; no tokens/passwords in output |
| Stale-claim recovery (`processing` lease expiry → requeue or `STALE_CLAIM`) | `pipeline/recovery.py`, beat task `ledgerlens.recover_stale_claims`, `celery_app.py` beat schedule; `test_stale_claim_requeues_and_ignores_fresh_processing`, `test_stale_claim_exhausted_marks_failed_structured`, `test_recovery_requeues_real_document_and_reprocesses` | stale processing doc requeued (attempt 2) with `document.recovered` event; fresh processing untouched; exhausted attempts → failed `STALE_CLAIM`; real fixture recovered and re-completed |
| Orphan blob GC | `pipeline/recovery.py::gc_orphan_blobs`, beat task `ledgerlens.gc_orphan_blobs`; `test_gc_orphan_blobs_and_staging_files` | old orphan blob + old `.part` removed; fresh orphans retained; referenced blob retained |
| Retries/backoff/timeouts + soft time limit | `pipeline/tasks.py` (`_handle_transient_failure`, `compute_retry_delay`, `SoftTimeLimitExceeded`), `test_compute_retry_delay_backoff_and_cap`, `test_transient_db_error_requeues_then_completes`, `test_transient_retries_exhausted_fail_structured`, `test_soft_time_limit_marks_timeout`, `test_celery_reliability_configuration` | OperationalError → doc queued, attempt+1, `job.retry_scheduled`, next delivery completes; 3 failures → failed `INTERNAL_ERROR` ("retries exhausted"); soft limit → failed `TIMEOUT`; celery config asserts acks_late/reject_on_worker_lost/limits/visibility/beat |
| Dedicated `llm` queue + deterministic fallback | `ai/llm_tasks.py`, `ai/llm.py` queue offload, `celery_app.py` routes, compose `worker-llm` (`-Q llm --concurrency=1`), `worker-beat`; `test_llm_queue_dispatch_eager_and_unavailable_fallback` | queue path returns schema result via eager task; broker/worker outage → `LlmResult(ok=False, error="llm_queue_unavailable:ConnectionError")` returned without raising |
| DB pool + statement timeout | `db.py`; `test_db_pool_and_statement_timeout_from_settings` | pool size/overflow/timeout match settings; `SHOW statement_timeout` = `15s` (default) |
| Redis-down read degradation | `cache.py` best-effort + `test_redis_down_reads_degrade_without_failing` | with Redis unreachable: upload completes, `/stats/overview` + `/stats/timeseries` 200, `/metrics` 200 |
| Web real auth + refresh + tokens UI + asset auth | `src/auth/{tokenStore,session,AuthContext}.ts(x)`, `src/api/{client,url,endpoints,sse}.ts`, `src/lib/useAssetUrl.ts`, `src/pages/settings/TokensCard.tsx`, `SettingsPage`, `LoginPage`; tests `session.test.ts`, `client.test.ts`, `sse.test.ts`, `TokensCard.test.tsx`; live E2E test 01 (wrong password rejected, JWT stored, refreshToken present, sign-out clears, sign-in again), test 02 (PDF canvas decoded from authenticated asset fetch), test 09 (create token shown once, list row, revoke → Revoked); demo E2E unchanged | 325 web tests green; live 10 + demo 1 green; 24 screenshots |
| Screenshot gate | `/var/tmp/opencode/shots/p6/` (24 PNGs); observer review → `docs/evidence/p6/SCREENSHOT-REVIEW.md` | verdict **PASS** — 01-login updated notice; 13-settings-dark has Sign-in & session + functional API tokens card (Active row + Revoke); 05 PDF page rendered with overlay; all dashboards/pages/demo unchanged; P2 nits only |
| Benchmarks | `eval/reports/perf-20261223-171452.json`; `docs/BENCHMARKS.md` (render + `--check`); `scripts/{bench.sh,bench_api.py,render_benchmarks.py}` | 1000-page digital API end-to-end **2.62 s** (382.3 pages/s; worker processing_ms 2410); 1000-page pipeline parse 1.167 s / parse+extract 2.557 s; OCR warm **2.092 pages/s** (cold 1.554); API p95: documents 47.44 ms, detail 50.35 ms, stats 101.27 ms, search keyword 151.26 ms, semantic 57.21 ms, hybrid 74.36 ms; upload ack p95 17.68 ms; 0 errors in reads/search/upload |
| Holds honored | `git remote -v` empty (no push before P8); `git ls-files` check for `eval/data`, `.env`, models, datasets, dist; only own-fixture demo assets | clean (see Holds check below) |
| Existing flows preserved | full API suite 278; full web suite 325; e2e live 10 + demo 1; smoke scripts updated to lazily login via `scripts/lib/api_curl.sh`; demo snapshot build script accepts `LL_API_TOKEN` | gate steps 1–3 |

## Review panel

**Round 1:** pending (dispatched after close commit; results appended below and in handoff).

## Residuals / follow-ups (non-blocking unless panel raises)

- Auth tokens remain in `localStorage` (documented residual risk); no per-resource role checks beyond
  authn; refresh revocation state lives in Redis (lost on Redis flush).
- 1,000-page benchmark runs with `extraction=never`, hash embeddings, lexical reranker (documented in
  `docs/BENCHMARKS.md`); real fastembed/LLM quality belongs to P7 evaluation.
- Rate limiting fails open on Redis outage; benchmark disables the limiter explicitly
  (`LL_RATE_LIMIT_ENABLED=false`) to measure endpoint latency, covered by auth smoke + unit tests.
- Existing smoke scripts (`smoke.sh`, `smoke_formats.sh`, `smoke_extract.sh`, `smoke_search.sh`,
  `build_demo.sh`) updated to authenticate lazily; not all were re-run in the P6 gate (P4/P3 smoke
  evidence stands for their payloads; auth path exercised by auth smoke + e2e).
- Timeout/retry unit tests run in Celery eager mode; `self.retry` scheduling path (non-eager broker)
  is covered by config assertions + `compute_retry_delay`, not by a live worker-kill test.
- Screenshot P2 nits (dashboard value truncation, small preview thumbnail, truncated reconcile
  title, login footer still says "Preview build").
- `docs/BENCHMARKS.md` numbers regenerate on every `scripts/bench.sh` run (latest artifact
  `eval/reports/perf-20261223-171452.json`).
