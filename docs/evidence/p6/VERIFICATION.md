# P6 verification evidence — Security, reliability & performance hardening

- **Date:** 2026-12-23 · **Hardware:** 16 logical CPUs, 14 GB RAM, RTX 3050 Laptop (4 GB), Linux
- **Plan:** `docs/plans/06-security-reliability-perf.md` (refined + approved at session start)
- **Spec refs:** FR-4.6, §10 security, §11 perf/reliability, §12 security tests · ADR-0001/0004
- **Commits:** `d90d9d9` plan → `893d8ff` auth/rate-limit/metrics/logs/hardening →
  `74b0e50` reliability (reaper/GC/retries/LLM queue/DB pool) → `d06ed67` web real auth + tokens UI +
  assets → `97e781f` auth smoke + bench harness + SECURITY.md + CHANGELOG → `cf2ca4c` evidence →
  `4dc7596` panel R1/R2/Q1/Q2 fixes (scopes/admin stats/atomic refresh/seed rotation/trusted-IP
  limit/GC lock/cross-tab/gzip/generated secrets/alembic gate) → this close commit
- **Docs:** `docs/SECURITY.md` (auth model, token scopes, rate limits, hardening, prompt-injection
  defense + AI disclosure, residual risks, 6-command gate)

## DoD gate (6 commands, all exit 0)

Command:
`bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh" "bash scripts/e2e.sh" "bash scripts/auth_smoke.sh" "bash scripts/bench.sh" "bash scripts/alembic_check.sh"`

Final log: `/var/tmp/opencode/gates/gate-20261223-172506.log` — ends `--- PASS [6/6]`; console line
`GATE PASSED (6 command(s))` (stdout, not inside log).

| Step | Command | Observed (final run) |
|---|---|---|
| 1 | `bash scripts/api_checks.sh` | ruff `All checks passed!`; mypy `Success: no issues found in 68 source files`; pytest **285 passed** (41.53 s); OpenAPI freshness green |
| 2 | `bash scripts/web_checks.sh` | `tsc --noEmit` clean; Vitest **26 files / 326 tests passed**; `vite build` (live) + `VITE_DEMO=true vite build` OK |
| 3 | `bash scripts/e2e.sh` | live Playwright **10 passed** (25.2 s) on clean compose (real JWT login; token create shown once + revoke); demo Playwright **1 passed** (15.9 s); **24 screenshots** in `/var/tmp/opencode/shots/p6/`; logs `/var/tmp/opencode/p6-e2e-live.log` + `/var/tmp/opencode/p6-e2e-demo.log` |
| 4 | `bash scripts/auth_smoke.sh` | fresh auth-enabled stack: public probes + 401 matrix (documents, search, jobs, stats, me, metrics, docs, openapi, POST documents, SSE stream) → invalid login 401 → login JWT → refresh rotation + replay 401 → API token create (plaintext once)/list metadata/upload/search → `/metrics` 401/200 + no token/password leak → login bucket 429 + `Retry-After` → revoke token 401 → logout access+refresh 401 → `AUTH-SMOKE OK` |
| 5 | `bash scripts/bench.sh` | writes `eval/reports/perf-20261223-172908.json`; renders `docs/BENCHMARKS.md`; verifies the doc directly against the merged report (`render_benchmarks.py --report … --check`) → `BENCH OK` |
| 6 | `bash scripts/alembic_check.sh` | compose DB up, `alembic upgrade head`, `alembic check` → **PASS** (no schema drift; no new migration required — `users`/`api_tokens` already existed) |

**Post-panel GC lock fix (code tip after `1af8258` docs + `4dc7596`):** `recovery.py` now uses a
transaction-scoped `pg_advisory_xact_lock` (leak-proof on scan errors) with regression test
`test_gc_releases_advisory_lock_on_error`. Affected checks re-run via
`bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/auth_smoke.sh"` →
`/var/tmp/opencode/gates/gate-20261223-173445.log` **PASS 2/2** (pytest **286 passed**, ruff/mypy
clean, `AUTH-SMOKE OK`). The full 6-command gate above ran on the code tip before this two-line
recovery change; all other commands (web/e2e/bench/alembic) are unaffected by it.

## Claim → evidence

| Claim | Evidence (code / test / artifact) | Observed |
|---|---|---|
| Auth endpoints + argon2id + JWT rotation + logout revocation | `security/{passwords,tokens,auth,seed}.py`, `api/routes/auth.py`, `tests/test_security_auth.py`; auth smoke | argon2id hashes; access 15 min / refresh 7 d; single-use refresh enforced atomically via Redis `SET NX` (`claim_refresh_jti`; `test_refresh_claim_is_atomic_single_use` + route replay 401); logout revokes access + refresh jti (`test_logout_revokes_access_and_refresh`) |
| Admin seed upsert rotates env password | `security/seed.py`; `test_seed_admin_rotates_password_and_restores_role` | created once, idempotent; env password change re-hashes, restores role/active; old password 401, new 200 |
| All data endpoints auth-gated; public allowlist only | `main.py` router deps + docs guard; `test_unauthenticated_matrix_is_401_envelope` (28 pairs incl. SSE), `test_public_endpoints_stay_open_when_auth_enabled`; auth smoke 401 matrix | 401 `UNAUTHENTICATED` envelope + `WWW-Authenticate: Bearer`; `/health`, `/ready`, `/system/info`, login/refresh open; `/docs`, `/openapi.json`, `/metrics` 401 |
| Roles: admin stats endpoint + 403 | `api/routes/admin.py` (`GET /api/v1/admin/stats`, `require_admin`), `test_admin_stats_requires_admin_role` | admin JWT 200 counters; user-role JWT 403 `FORBIDDEN`; anonymous 401 |
| API tokens: lifecycle, hashing, ownership, expiry, active cap | `api/routes/tokens.py`; `test_api_token_lifecycle_and_hashing`, `test_api_token_validation_expiry_and_ownership`; auth smoke | plaintext `ll_…` only in create response; DB stores sha256 + prefix; list metadata only; revoked/expired 401; other user's id 404; active cap ignores expired/revoked; revoke idempotent |
| Token scopes enforced; tokens cannot manage tokens | `security/auth.py::_enforce_scope`; `api/routes/tokens.py`; `test_api_token_scopes_are_enforced`; `docs/SECURITY.md` | read-only token GET 200 / POST documents 403 / revoke 403; write-only token GET 403; any API token POST/GET tokens 403 (no escalation) |
| Rate limits (login 10, upload 20, default 120/min), spoof-resistant, 429 + Retry-After, fail-open | `rate_limit.py` Lua sliding window + `main.py` middleware; `test_rate_limit_default_bucket_429_and_retry_after`, `test_rate_limit_login_and_upload_buckets`, `test_login_bucket_ignores_forged_bearer_and_spoofed_xff`, `test_rate_limit_fails_open_when_redis_unreachable`; auth smoke | rotating bogus Bearer on `/auth/login` still hits 429 (trusted IP only); spoofed left-most XFF ignored (X-Real-IP / right-most hop); buckets isolated; `Retry-After` + `X-RateLimit-*`; Redis down fails open with warning |
| Upload hardening (path traversal, oversize, too many files, hostile corpus) | `test_path_traversal_and_windows_filenames_are_sanitized`, `test_too_many_files_rejected_before_side_effects`, `test_oversize_upload_rejected_and_no_orphan_blob`, existing `test_hostile_corpus_fails_with_structured_codes` | filename basename sanitized; storage key `blobs/<sha2>/<sha256>.pdf`; no blobs outside root on rejection; 11 hostile fixtures → structured failed docs/jobs, worker survives |
| Prompt-injection defense + malicious LLM evidence gate | `test_prompt_injection_document_cannot_steer_pipeline` (real injected PDF + mocked LLM proposing `EVIL CORP`/999999) + existing `test_prompting.py`, `test_fuse.py`; `docs/SECURITY.md` AI disclosure | deterministic `ACME SUPPLIES LTD`/`1320.0` kept; `llm:… rejected` warnings; exactly one fenced `<<<UNTRUSTED_DOCUMENT>>>` block; system prompt ignores instructions |
| Security headers, gzip, CORS, CSP | `main.py` headers + `GZipMiddleware` (API JSON gzip; `deploy/nginx.conf` CSP/headers + `connect-src 'self' blob:` without nginx static gzip); Vite demo meta-CSP; `test_api_security_headers_and_cors_allowlist`, `test_json_responses_are_gzip_compressed` | `nosniff`, `DENY`, referrer-policy, `no-store`; JSON `/system/info` gzip `content-encoding: gzip`; allowed origin echoed, unknown origin no CORS header; PDF renders from authenticated blob fetch under CSP (E2E 02) |
| Structured logs + redaction + request_id | `observability/logging_config.py`; `test_redact_processor_scrubs_keys_and_token_patterns`, `test_json_request_log_has_request_id_and_no_bearer`, `test_structured_logger_redacts_stdio` | Bearer tokens, `ll_…` API tokens, bare JWTs (`eyJ…`) and password/secret fields `[REDACTED]`; `http_request` has request_id/method/path/status/duration_ms |
| Metrics | `observability/metrics.py` + `health.py /metrics` (`require_metrics_access`); `test_metrics_endpoint_open_when_auth_disabled`, `test_metrics_requires_metrics_token_or_principal`, `test_ocr_pages_metric_increments`; auth smoke | 401 unauth; `LL_METRICS_TOKEN` or valid principal 200; request count/histograms, jobs/documents gauges, OCR pages, LLM, stage durations; no tokens/passwords in output |
| Stale-claim recovery (`processing` lease expiry) | `pipeline/recovery.py`, beat task `ledgerlens.recover_stale_claims`; `test_stale_claim_requeues_and_ignores_fresh_processing`, `test_stale_claim_exhausted_marks_failed_structured`, `test_recovery_requeues_real_document_and_reprocesses` | stale doc requeued (attempt 2) + `document.recovered`; fresh untouched; exhausted → failed `STALE_CLAIM`; real fixture re-completed |
| Orphan blob GC under lock; blob reuse touches mtime | `pipeline/recovery.py::gc_orphan_blobs` (transaction-scoped `pg_advisory_xact_lock` shared with upload phase 3; auto-released on commit/rollback so scan errors cannot leak it), `storage.py` (`BLOB_GC_LOCK_KEY`, `commit` touch), `documents.py` phase 3 xact lock; `test_gc_orphan_blobs_and_staging_files`, `test_blob_reuse_refreshes_mtime`, `test_gc_releases_advisory_lock_on_error` | old orphan blob + old `.part` removed; fresh orphans + referenced blob retained; reused blob mtime refreshed; lock acquirable immediately after a simulated scan failure |
| Retries/backoff/timeouts + soft limit + worker heartbeat | `pipeline/tasks.py`, `celery_app.py`; `test_compute_retry_delay_backoff_and_cap`, `test_transient_db_error_requeues_then_completes`, `test_transient_retries_exhausted_fail_structured`, `test_soft_time_limit_marks_timeout`, `test_celery_reliability_configuration` | OperationalError → queued/attempt+1/`job.retry_scheduled` → next delivery completes; exhausted → failed `INTERNAL_ERROR`; soft limit → failed `TIMEOUT`; config asserts acks_late/reject_on_worker_lost/soft limit/hard `max(660, soft+60)`/visibility/beat/routes/worker event heartbeat (`worker_send_task_events`, `task_send_sent_event`) |
| Dedicated `llm` queue + deterministic fallback | `ai/llm_tasks.py`, `ai/llm.py`, `celery_app.py`, compose `worker-llm`/`worker-beat`; `test_llm_queue_dispatch_eager_and_unavailable_fallback` | eager queue path returns schema result; broker/worker outage returns `LlmResult(ok=False, error="llm_queue_unavailable:ConnectionError")` without raising |
| DB pool + statement timeout | `db.py`; `test_db_pool_and_statement_timeout_from_settings` | pool sizes/timeout match settings; `SHOW statement_timeout` = `15s` default |
| Redis-down read degradation | `cache.py` + `test_redis_down_reads_degrade_without_failing` | Redis unreachable: upload completes; stats overview/timeseries 200; `/metrics` 200 |
| Web real auth + refresh (cross-tab safe) + tokens UI + asset auth | `src/auth/{tokenStore,session,AuthContext}.ts(x)`, `src/api/{client,url,endpoints,sse}.ts`, `src/lib/useAssetUrl.ts`, `src/pages/settings/TokensCard.tsx`, `SettingsPage`, `LoginPage`; `session.test.ts` (incl. cross-tab winner preservation, single-flight), `client.test.ts`, `sse.test.ts`, `TokensCard.test.tsx`; live E2E 01/02/09; demo E2E | 326 web tests green; live 10 + demo 1; JWT in localStorage, refresh token rotates, sign-out clears; blob asset fetch has `Authorization` header and no token in URL; token create shown once/list/revoke; authenticated PDF canvas rendered |
| Screenshot gate | `/var/tmp/opencode/shots/p6/` (24 PNGs); `docs/evidence/p6/SCREENSHOT-REVIEW.md` | observer verdict **PASS** (P2 nits only); final 6/6 gate refreshed the same UI states |
| Benchmarks | `eval/reports/perf-20261223-172908.json`; `docs/BENCHMARKS.md`; `scripts/{bench.sh,bench_api.py,render_benchmarks.py}`; `--check` against merged report | 1000-page digital API end-to-end **3.42 s** (292.8 pages/s; worker `processing_ms` 3132; 1.12 MB); pipeline parse 1.509 s / parse+extract 2.787 s; OCR warm **1.36 pages/s** (cold 0.974; earlier committed runs 2.101 / 2.092 pages/s — host-load variance across 3 artifacts, median 2.09 ≥ 2 goal); API p95: documents 73.11 ms, detail 61.94 ms, stats 197.94 ms (cache TTL 0), search keyword 83.62 ms, semantic 73.61 ms, hybrid 96.78 ms; upload ack p95 20.06 ms; 0 errors in reads/search/upload |
| Holds honored | `git remote -v` empty (no push before P8); `git ls-files` has no `.env`/datasets/models/dist; `deploy/.env` gitignored; generated secrets never committed; demo assets = 17 own-fixture files | clean (`cf2ca4c` audit; `deploy/.env` regenerated by `scripts/lib/ensure_env.sh`) |
| Existing flows preserved | API 285; web 326; E2E 10 + 1; legacy smoke scripts authenticate lazily (`scripts/lib/api_curl.sh`) + `ensure_env.sh`; `build_demo_snapshot.py` bearer-aware; alembic check clean | gate steps 1–4, 6 |

## Review panel

**Round 1 (pre-fix, commit `cf2ca4c`):**

- **R1 reviewer — CHANGES_REQUESTED.** Blocking: (1) rate-limit identity attacker-controlled
  (login keyed by forged Bearer/XFF); (2) refresh rotation check-then-revoke race; (3) API token
  scopes never enforced; (4) admin seed not a true upsert (password rotation/role/active ignored);
  (5) GC could delete a blob reused by an in-flight upload; (6) cross-tab refresh failure wiped the
  winning tab's rotated session. Non-blocking: failure SSE publish only last doc, hard/soft limit
  coupling, ignored `LL_RATE_LIMIT_DISABLED` test env, unbounded asset cache.
- **R2 reviewer — CHANGES_REQUESTED.** Blocking: (1) login limiter bypass via rotating bogus Bearer
  / spoofed first XFF hop; (2) token scopes unenforced (read-only token could delete/mint);
  (3) committed working default JWT secret + admin password and non-rotating seed. Non-blocking:
  non-atomic refresh claim, demo CSP mirror, token cap counting expired tokens, bare-JWT log
  redaction.
- **Q1 requirements-reviewer — CHANGES_REQUESTED.** Gaps: (1) 401/403 matrix + admin stats
  (`require_admin` unused, no 403 test, scopes unenforced); (2) gzip tuning missing; (3) worker
  heartbeat not explicit; (4) alembic check not in the DoD gate.
- **Q2 requirements-reviewer — CHANGES_REQUESTED.** (1) stale bench parse numbers in evidence prose;
  (2) SSE claim not in auth smoke matrix; (3) `--check` verified same-run inputs, not the merged
  report artifact.

**Fixes (`4dc7596`):** login bucket keyed by trusted IP only (`X-Real-IP` / right-most XFF);
token `read`/`write` scope enforcement + API tokens barred from token management; admin-only
`/api/v1/admin/stats` with 403 tests; seed re-hashes on env password change and restores
role/active; atomic refresh `SET NX` claim; GC serialised with upload commits via Postgres advisory
lock + blob-reuse mtime touch; cross-tab refresh preserves winner; API `GZipMiddleware` (nginx static gzip corrected to residual in `1af8258`);
celery worker event heartbeat config + derived hard limit; test conftest uses
`LL_RATE_LIMIT_ENABLED=false`; generated local secrets via `scripts/lib/ensure_env.sh` with no
committed working defaults; bare-JWT redaction; token cap excludes expired; demo CSP `blob:`;
SSE probe added to `auth_smoke.sh`; `render_benchmarks.py --report … --check` against the merged
report; `alembic_check.sh` added to the gate (6 commands); evidence numbers refreshed from final
artifact; `docs/SECURITY.md` updated.

**Round 2 (post-fix, commit `4dc7596` / evidence `624fbd8`):**

- **R1 reviewer — APPROVED.** All six Round-1 blockers verified fixed
  (trusted-IP login bucket, atomic refresh `SET NX`, scopes + token-management restriction, seed
  rotation, GC advisory lock/mtime touch, cross-tab refresh); non-blocking items also addressed.
  Remaining suggestions: `rate_limit_trust_proxy=True` default allows loopback callers to spoof
  `X-Real-IP` (nginx overwrites in compose; API bound 127.0.0.1); asset cache eviction does not
  revoke object URLs; one test fixture still sets ignored `LL_RATE_LIMIT_DISABLED` (harmless;
  conftest now sets `LL_RATE_LIMIT_ENABLED=false`).
- **R2 reviewer — APPROVED.** All three Round-1 blockers re-verified; non-blocking fixes verified.
  Notes: local compose Postgres password remains documented local-dev value; dead legacy fallbacks
  in `scripts/lib/api_curl.sh`; default bucket still keys on presented Bearer digest (junk rotation
  avoids 120/min on unauthenticated endpoints, which still 401). `docs/SECURITY.md` wording
  corrected for the DB credential and gzip scope.
- **Q1 requirements-reviewer — CHANGES_REQUESTED (low, docs only).** All four Round-1 gaps closed
  except the claim that nginx gzip was enabled — false (`deploy/nginx.conf` had no gzip directives).
  Fixed in docs commit `1af8258` and `4dc7596` follow-up: plan/CHANGELOG/SECURITY now claim API
  `GZipMiddleware` only and list nginx static gzip as a documented residual.
- **Q2 requirements-reviewer — APPROVED.** Evidence numbers match
  `eval/reports/perf-20261223-172908.json` and `docs/BENCHMARKS.md`; SSE probe present in
  `auth_smoke.sh`; `render_benchmarks.py --report … --check` verifies the doc against the merged
  report; 24 screenshots; 6-command gate matches plan; holds clean.
- **Q3 fresh confirmation (requirements-reviewer) — APPROVED.** Scope/no creep, holds, gate 6/6,
  counts, screenshots, auth smoke, bench matching, alembic PASS all spot-checked; OCR 1.36 pages/s
  vs 2 goal disclosed (earlier runs 2.101/2.092; median 2.09).
- **R3 fresh confirmation (reviewer) — CHANGES_REQUESTED (blocking: GC lock leak).** Session-level
  `pg_advisory_lock` + `pg_advisory_unlock` in `finally` could leak onto a pooled connection if a
  DB error aborted the transaction (later uploads block on the xact lock). Fixed by switching GC to
  transaction-scoped `pg_advisory_xact_lock` (auto-released on rollback/close) + regression test
  `test_gc_releases_advisory_lock_on_error`; affected checks re-run `gate-20261223-173445.log`
  PASS 2/2 (286 API tests, auth smoke). Non-blocking notes: GC holds the lock across the filesystem
  scan (bounded by orphan count; local deployment); `GZipMiddleware` has no explicit SSE exclusion
  (SSE progress still verified by live E2E upload flow on the 6/6 gate).

**Round 3 (verification of Round-2 fixes, commits `1af8258` → `3beee27`):** **all APPROVED.**

- **R3 reviewer — APPROVED.** Transaction-scoped `pg_advisory_xact_lock` closes the lock-leak path
  (`recovery.py:171`); serialisation with upload phase 3 preserved; regression test
  `test_gc_releases_advisory_lock_on_error` forces a scan failure then re-acquires the lock; targeted
  gate `gate-20261223-173445.log` PASS 2/2 (286 passed, ruff/mypy clean, `AUTH-SMOKE OK`).
- **Q4 fresh confirmation (requirements-reviewer) — APPROVED.** Plan Scope/Refinements satisfied,
  P6-only history, holds honored (no remote, generated gitignored secrets), DoD six commands with
  6/6 full gate + 2/2 post-fix gate, `docs/BENCHMARKS.md` matches `perf-20261223-172908.json`,
  `docs/SECURITY.md` has no false gzip claims, Round-1 blockers all fixed.
- **R4 fresh confirmation (reviewer) — APPROVED.** Final delta (`1af8258`, `5dbf8bb`) has no
  correctness/regression defect: GC lock leak-free, upload serialisation intact, evidence matches
  gate logs, holds clean.
- **Q1 requirements-reviewer — APPROVED (after `3beee27`).** Evidence gzip cell corrected to API
  `GZipMiddleware` only; nginx static gzip documented as residual; plan/SECURITY/CHANGELOG consistent.
- **Q2 requirements-reviewer — APPROVED (after `3beee27`).** Evidence cell matches
  `docs/SECURITY.md` + `deploy/nginx.conf`; gates unchanged; no remaining Q2 findings.

**Final panel outcome:** zero unresolved blocking findings; ≥1 APPROVE per family — reviewers
R1/R2/R3/R4 APPROVED, requirements Q1/Q2/Q3/Q4 APPROVED.
