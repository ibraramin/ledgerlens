# Plan 6 — Security, reliability, performance hardening

- **Owner:** orchestrator · **Status:** active (approved 2026-12-23) · **Est:** 4–5 h
- **North-star link:** brief “ensure smooth performance, high speed, scalability, reliability, and
  strong security”; brief Task 4/7 (failed-job reprocessing, failure scenarios).
- **Spec refs:** §10 security, §11 perf, FR-4.4/4.6, §12 security tests.

## Scope
- Auth: `users` seed admin (env), argon2id hashing, `POST /auth/login`, `/auth/refresh`, `/auth/me`,
  JWT access+refresh; `api_tokens` CRUD + bearer verification; protect all data endpoints, SSE, page
  images, metrics (token); demo/dev bypass only via explicit `AUTH_DISABLED=true` (documented, never
  default in prod compose).
- Rate limiting: Redis sliding window middleware (general 120/min, upload 20/min, login 10/min),
  headers + 429 Retry-After; tests.
- Upload hardening review: magic bytes all formats, size caps, zip-bomb / xlsx entry-size + row caps,
  image pixel cap, PDF page cap, filename sanitize, storage-key safety, encrypted PDF handling;
  security headers + CORS allowlist on nginx/api; CSP for web.
- Prompt-injection defense final: delimiter + system instruction, strict schema, tests with
  adversarial corpus (ignore previous instructions / exfiltrate prompt / output script) asserting
  extracted canonical output only; document AI disclosure.
- Reliability: Celery acks_late, retries w/ backoff + jitter, soft/hard time limits, DLQ semantics
  (failed jobs list + reprocess), worker heartbeat; idempotent tasks; `locked`/visibility states;
  stale-claim recovery (lease/reaper for documents stranded in `processing` after a worker crash —
  R1 P1 note); DB connection/pool settings; graceful LLM unavailability; SSE reconnect; Redis-down
  degradation for API reads (best effort).
- Observability: structlog JSON logs w/ request_id, redaction; Prometheus `/metrics` (req count/latency
  histogram, queue depth, stage durations, llm latency, ocr pages); `/system/info`; admin stats.
- Performance: baseline bench (`scripts/bench.sh`): 1000-page digital PDF, OCR pages/s, API read p95
  (locust/k6 or asyncio script), upload throughput, search p95; tune (pool sizes, worker concurrency,
  HNSW ef_search, statement timeouts, caching, gzip); write `docs/BENCHMARKS.md` with real numbers.
- Tests: auth matrix (401/403), token revocation, rate limit, hostile corpus (zip/image bombs,
  magic mismatch, path traversal names, oversized), injection docs, retry/DLQ, timeouts.

## Refinements (session start 2026-12-23, approved)
- **Auth default secure:** `LL_AUTH_DISABLED=false` default; tests set `LL_AUTH_DISABLED=true` in
  `conftest.py`; dedicated security tests toggle env + `get_settings.cache_clear()`. Compose and
  `.env.example` keep auth enabled; `/health`, `/ready`, `/api/v1/system/info`, `/api/v1/auth/login`,
  `/api/v1/auth/refresh` public; every other router mounted with `Depends(require_auth)`; `/metrics`
  guarded by `LL_METRICS_TOKEN` (or any valid principal when unset). `/docs`/`/openapi.json` gated
  unless auth disabled.
- **JWT:** HS256; access 15 min, refresh 7 d with `jti`; refresh rotation; logout Blacklists `jti`
  in Redis (TTL = remaining expiry); ephemeral random secret generated (with warning) when
  `LL_JWT_SECRET` unset so no secret lives in code; compose sets it from `deploy/.env`.
- **Admin seed:** on app startup lifespan when `LL_ADMIN_EMAIL` + `LL_ADMIN_PASSWORD` set
  (idempotent upsert of argon2id hash); `.env.example` documents local-only dev credentials.
- **API tokens:** `ll_<8 hex prefix>_<urlsafe secret>`; only SHA-256 hex + prefix stored; plaintext
  returned once on create; list never returns hash/plaintext; revoke sets `revoked_at` (404 when
  unknown/other user); expired or revoked → 401; `last_used_at` updated (throttled).
- **No migration expected:** `users`/`api_tokens` exist from `b3c4d5e6f7a8`; verify `alembic check`.
- **Rate limiter:** Redis sorted-set Lua sliding window, keyed by bearer token hash or client IP
  (X-Forwarded-For aware), buckets login 10/min, upload (`POST /api/v1/documents`) 20/min, default
  120/min; 429 `RATE_LIMITED` + `Retry-After` (ceiling seconds); fail-open + warning when Redis is
  unavailable; `LL_RATE_LIMIT_DISABLED` for unrelated tests.
- **Reliability:** Celery `acks_late`, `reject_on_worker_lost`, prefetch 1, soft limit =
  `document_timeout_s`, hard = +60 s (`SoftTimeLimitExceeded` → structured `TIMEOUT` fail); transient
  infra errors retry with exponential backoff+jitter up to `max_attempts` (claim released to
  `queued`); reaper (Celery beat every 60 s + importable function) requeues `processing` docs whose
  `updated_at` is older than `LL_STALE_CLAIM_TIMEOUT_S` (attempts capped → failed `STALE_CLAIM`);
  blob GC removes unreferenced blobs + stale `.part` files older than `LL_ORPHAN_GRACE_S`; LLM calls
  optionally routed through dedicated `llm` queue (single-concurrency worker, Redis result backend,
  deadline-bounded, deterministic fallback when unavailable); DB pool/timeout config; Redis-down
  reads degrade (stats fall back to DB, cache/SSE publish best effort).
- **Observability:** `logging_config.py` structlog JSON + request_id contextvar + redaction filter
  (Authorization/Bearer/token/password fields never emitted); Prometheus default registry with
  request counter/histogram middleware, OCR page counter, LLM latency histogram, stage duration
  histogram, job/document gauges refreshed at scrape; `/metrics` text exposition.
- **Web (P5 residual):** real login/refresh/logout via `AuthContext`; `tokenStore` stores access +
  refresh + expiry, refreshes on 401/expiry; Settings tokens card functional (create → show once,
  list, revoke); `file`/page-image/PDF fetches use authenticated `fetch → blob:` URLs (no tokens in
  query strings); live E2E logs in via real form; demo snapshot mode keeps local stub.
- **Bench:** `scripts/bench.sh` runs OCR pages/s, 1000-page digital end-to-end, concurrent API read
  p95, upload ack, search p95 → `eval/reports/perf-*.json`; `scripts/render_benchmarks.py` renders
  and verifies `docs/BENCHMARKS.md` against the JSON so numbers cannot drift.
- **Evidence gates:** screenshot gate for real login + tokens UI (observer), parallel panel
  (R1/R2 + Q1/Q2), `task-gate.sh` on api_checks, web_checks, e2e, auth smoke, bench, alembic check.
- **Panel R1 resolution (2026-12-23):** enforceable token scopes (`read`/`write`; API tokens cannot
  manage tokens), admin stats endpoint (`/api/v1/admin/stats`, `require_admin` 403), seed rotates the
  admin password hash/role/active state on env change, atomic refresh `SET NX` claim, rate-limit
  login bucket keyed by trusted IP (right-most XFF / `X-Real-IP`, ignoring forged bearer), GC/upload
  serialised via Postgres advisory lock + blob-reuse mtime touch, cross-tab refresh preserves the
  winning tab session, API `GZipMiddleware` gzip (nginx static gzip intentionally not enabled), worker event heartbeat config, alembic check
  added to the gate, no committed working secrets (`scripts/lib/ensure_env.sh` generates per-machine
  secrets into gitignored `deploy/.env`).

## DoD
`task-gate.sh` with six commands (exit 0):
1. `bash scripts/api_checks.sh` — ruff + mypy + pytest incl. security suite.
2. `bash scripts/web_checks.sh` — tsc + Vitest + live/demo builds.
3. `bash scripts/e2e.sh` — Playwright live (real login) + demo, screenshots.
4. `bash scripts/auth_smoke.sh` — fresh compose with auth enabled: login → refresh → API token →
   upload → search → metrics 401/200 → 429 check.
5. `bash scripts/bench.sh` — writes `eval/reports/perf-*.json`; validates `docs/BENCHMARKS.md`
   (directly against the committed merged report via `render_benchmarks.py --report … --check`).
6. `bash scripts/alembic_check.sh` — upgrade + `alembic check` against the compose DB.
Plus screenshot gate + parallel panel; evidence `docs/evidence/p6/VERIFICATION.md`.

## Acceptance
- All data endpoints auth-gated; no secret/PII in logs; rate limits enforced; hostile corpus handled.
- Failure scenarios end in structured `failed` + retryable job, never crash/hang; timeout bounded.
- Bench numbers recorded (p50/p95, pages/s, 1000-page wall time) with reproducible commands.
