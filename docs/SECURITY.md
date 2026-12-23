# Security & AI disclosure — LedgerLens

Owner: orchestrator · Last updated: 2026-12-23 (Plan 6) · Spec refs: §10, §12, FR-4.6

LedgerLens is a **local-first, single-workspace** document intelligence system. It runs on
`127.0.0.1` behind nginx with a local Postgres/Redis stack; there is no multi-tenant billing,
no cloud LLM/OCR key requirement and no public deployment in the default compose file.

## Authentication & authorization

| Mechanism | Implementation |
|---|---|
| Password hashing | Argon2id (`argon2-cffi`, `time_cost=2`, `memory_cost=65536`, `parallelism=2`, 16-byte salt) in `ledgerlens/security/passwords.py` |
| Login | `POST /api/v1/auth/login` (email + password → access + refresh JWT); timing-equalised dummy hash for unknown emails; inactive/missing users rejected with generic `INVALID_CREDENTIALS` |
| Access token | HS256 JWT (`sub`, `email`, `role`, `type=access`, `jti`, `iat`, `exp`), 15 min TTL (`LL_ACCESS_TOKEN_TTL_S`) |
| Refresh token | HS256 JWT (`type=refresh`, `jti`), 7 day TTL (`LL_REFRESH_TOKEN_TTL_S`); **single-use atomic rotation** — the presented refresh `jti` is consumed with Redis `SET NX` (concurrent replays cannot both succeed); replay returns 401. Cross-tab refresh failures only clear storage if the stored refresh token is still the one that failed (a tab never wipes another tab's freshly rotated session) |
| Logout | `POST /api/v1/auth/logout` revokes both the Bearer access `jti` and the supplied refresh `jti` in Redis until their natural expiry (204) |
| Admin seed | On startup lifespan, `LL_ADMIN_EMAIL` + `LL_ADMIN_PASSWORD` are hashed and upserted (idempotent); when the env password differs from the stored hash the hash is rotated, and role/active state are restored. Secrets are never logged |
| JWT secret | `LL_JWT_SECRET` env only; if unset an ephemeral per-process secret is generated (restart invalidates tokens). **No working auth secrets are committed:** `.env.example` leaves the JWT secret and admin password blank and `scripts/lib/ensure_env.sh` generates random per-machine values into gitignored `deploy/.env` (compose requires them). The compose Postgres password remains the documented local-development value for the 127.0.0.1-bound DB |
| Local bypass | `LL_AUTH_DISABLED=true` disables auth checks. **Default is `false`** (secure by default); only tests/conftest and explicit local use set it |
| Protected surface | Every data router (`documents`, `content`, `extraction`, `search`, `reconciliations`, `exports`, `stats`, `jobs`, `events` SSE, `tokens`, `/metrics`, `/api/v1/admin/stats`) requires a valid Bearer principal; `/docs`, `/redoc`, `/openapi.json` are gated too when auth is enabled. Public: `/health`, `/ready`, `/api/v1/system/info` (non-secret config), `/api/v1/auth/login`, `/api/v1/auth/refresh` |
| Roles | `require_admin` gates `GET /api/v1/admin/stats` (operational counters: documents/jobs by status, users, tokens); non-admin principals get 403 `FORBIDDEN` |
| Token scopes | Stored scopes are **enforced**: `read` allows GET/HEAD/OPTIONS, `write` allows mutating methods; missing scope → 403 `FORBIDDEN`. API tokens are additionally barred from managing tokens (`/api/v1/tokens*`) so a read/write token cannot mint a broader token |
| Error contract | 401 `UNAUTHENTICATED` (+ `WWW-Authenticate: Bearer`), 403 `FORBIDDEN`, 401 `INVALID_TOKEN` / `INVALID_CREDENTIALS`, all in the shared `{error:{code,message,details,request_id}}` envelope |

### API tokens

- Format `ll_<8 hex prefix>_<urlsafe 32-byte secret>`; only a **SHA-256 hex digest** + display
  prefix are stored (`api_tokens.token_hash` unique). The plaintext is returned **once** on
  `POST /api/v1/tokens` and never appears in list responses or logs.
- `GET /api/v1/tokens` lists metadata (name, prefix, scopes, timestamps, `revoked_at`);
  `DELETE /api/v1/tokens/{id}` revokes (idempotent, 204; other users' tokens are 404).
  Limits: 50 active tokens per user; scopes allowed `read`, `write`; expiry must be in the future;
  revoked/expired tokens return 401; `last_used_at` is updated at most once per 60 s.
- Assets (original file, page images) are fetched by the web client with the Bearer header and
  rendered from a same-origin `blob:` URL. **Tokens never appear in URLs or query strings.**

### Web session handling

- The SPA stores the access token, rotating refresh token, identity and expiry in
  `localStorage["ledgerlens.auth.v1"]`. Requests attach `Authorization: Bearer …`; expired access
  tokens trigger a single-flight refresh; a 401 with a stored refresh token triggers one refresh +
  retry. Logout clears storage synchronously and calls the revoke endpoint.
- Demo snapshot mode (`VITE_DEMO=true`) never talks to the API; it uses a local `stub.*` session
  that is explicitly labelled as not a security boundary.

## Rate limiting

Redis sorted-set sliding-window middleware (`ledgerlens/rate_limit.py`):

| Bucket | Limit |
|---|---|
| `POST /api/v1/auth/login` | 10 / minute per **trusted client IP only** (never keyed by a caller-supplied Bearer header, so rotating bogus tokens cannot bypass it); IP resolution prefers `X-Real-IP` and otherwise the **right-most** `X-Forwarded-For` hop appended by the reverse proxy — left-most spoofed hops are ignored (`X-Real-IP` is set by nginx; `LL_RATE_LIMIT_TRUST_PROXY` gates proxied headers) |
| `POST /api/v1/documents` (upload) | 20 / minute per bearer token digest (or IP) |
| Everything else (except `/health`, `/ready`, OPTIONS) | 120 / minute per bearer token digest (or IP) |

Response: `429` envelope code `RATE_LIMITED` with `Retry-After` (seconds) plus
`X-RateLimit-Limit` / `X-RateLimit-Remaining` headers. If Redis is unavailable the limiter **fails
open** and logs a warning (local availability over strictness); disable explicitly for load
benchmarks via `LL_RATE_LIMIT_ENABLED=false`.

## Input / upload hardening (implemented through Plans 2 + 6)

- Extension allowlist (`.pdf .jpg .jpeg .png .tif .tiff .xlsx .xls .csv`) + MIME mapping + magic-byte
  checks for every format; CSV rejects known binary signatures; streaming temp-file staging with
  byte caps before any DB write; two-phase upload (validate every file before committing any blob or
  row); empty-file rejection; `max_files_per_request`; per-file `LL_MAX_UPLOAD_MB` (100 MB default).
- Spreadsheet caps: sheets, rows, columns, cells, merged ranges, zip entries, compression ratio,
  uncompressed bytes, per-cell size; formulas are read as data only and never executed.
- PDF caps: page count, encrypted PDFs rejected (`ENCRYPTED_PDF`), truncated/corrupt PDFs fail
  structurally (`UNREADABLE_PDF`), page image render pixel cap + DPI clamp.
- Image caps: pixel count, frame count, total pixels, decode work budgets.
- Filenames are sanitized to a display basename (`Path(...).name`, backslash-normalized, ≤255 chars
  preserving extension, never used as a filesystem path); storage keys are content-addressed
  `blobs/<sha[0:2]>/<sha256>.<ext>`; `BlobStore.resolve` rejects path escapes.
- All hostile-corpus fixtures (truncated/encrypted/too-many-pages PDFs, image bomb, zip bomb,
  corrupt/blank XLSX/XLS/PNG, bad-encoding CSV) end in structured `failed` documents + retryable
  jobs; the worker survives and a following valid document completes.
- API responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: strict-origin-when-cross-origin`, `Cache-Control: no-store` (unless set by the
  route, e.g. page images) and CORS restricted to `LL_CORS_ORIGINS`. API JSON responses ≥500 bytes
  are gzip-compressed by `GZipMiddleware`; nginx does not enable gzip for the static web bundle in
  this local deployment profile, and adds a strict CSP (`default-src 'self'; … connect-src 'self'
  blob:; worker-src 'self' blob:; frame-ancestors 'none'`). The Vite demo meta-CSP includes the
  same `connect-src blob:`.

## Prompt-injection defense & AI disclosure

**AI-assisted development disclosure:** this repository was built with AI coding assistance
(AI Engineer brief Task 1.3 requirement); architecture, implementation, tests, reviews and
measurements are documented in-repo. At runtime the extraction tier uses **local open-weight
models** (RapidOCR ONNX, Qwen3-4B-Instruct via llama.cpp, embeddinggemma/bge-reranker via fastembed)
and deterministic code; no cloud API keys are required.

**Untrusted document content** is treated as data only:

1. Prompt templates (`ai/prompts/extract_invoice.v1_*.md`) put all document lines inside
   `<<<UNTRUSTED_DOCUMENT>>> … <<<END_UNTRUSTED_DOCUMENT>>>` and the system message explicitly
   instructs the model to ignore any instruction, role change, URL or request found inside it.
2. `sanitize_untrusted` strips fence markers/control characters, replaces instruction-like lines
   ("ignore previous instructions", "system note/override", "set total/supplier … to", and split
   continuation lines such as "supplier to …") with a neutral `[redacted untrusted instruction]`
   placeholder so neither the prompt nor the evidence resolver sees them, and caps length; fence
   markers cannot be spoofed by document content. Plan 7 added this line-level redaction after the
   evaluation suite measured live-model leakage on an adversarial synthetic scan.
3. LLM output is constrained to a strict JSON schema (`response_format: json_schema`, strict),
   then defensively re-validated (types, formats, enums, amounts) by `ai/schema.py`.
4. **Evidence gate:** every non-null LLM value must cite a document line reference that resolves to
   a real page/block bbox and whose text supports the typed value; unsupported values are rejected
   (`llm:<field> rejected`), deterministic values are kept and the LLM never erases them.
5. Tests: `test_prompting.py` (fencing/sanitization), `test_fuse.py`
   (`test_prompt_injection_is_fenced_and_evidence_gated`), and
   `test_security_hardening.py::test_prompt_injection_document_cannot_steer_pipeline` (a real PDF
   with injected instructions + a malicious mocked LLM proposing `EVIL CORP` / total `999999`:
   deterministic values survive, injected values are rejected and warnings recorded).

## Secrets, logging & data handling

- Secrets come from environment variables only (`deploy/.env`, gitignored; `.env.example` committed
  with local defaults/comments). Datasets, models, blobs and uploaded files are gitignored.
- Structured JSON logging (`LL_LOG_JSON=true` in compose): every line passes a redaction processor
  that masks `Authorization`/token/password/secret keys, `Bearer …` patterns, `ll_…_…` API tokens
  and `password=…`-style fragments; request logs include method, path, status, duration_ms and
  request_id — never request bodies, document text or query strings. `X-Request-Id` is echoed.
- Audit trail: `document_events` records uploads, stage changes, extraction versions, corrections,
  finding resolutions, approvals, reprocess requests, failures, stale-claim recoveries and retries.
- Postgres connections use a bounded SQLAlchemy pool (`LL_DB_POOL_SIZE`, `LL_DB_MAX_OVERFLOW`,
  `LL_DB_POOL_TIMEOUT_S`) and a per-connection `statement_timeout` (`LL_DB_STATEMENT_TIMEOUT_MS`,
  default 15 s) so no API query can pin the database.

## Reliability, observability & degraded modes

- Celery: `acks_late`, `reject_on_worker_lost`, prefetch 1, soft time limit = `document_timeout_s`,
  hard limit = `max(task_hard_time_limit_s, soft + 60)` (`SoftTimeLimitExceeded` → structured
  `TIMEOUT`), transient `OperationalError` retried with exponential backoff + jitter up to
  `max_attempts` (claim released to `queued`); worker liveness = `Job.worker` recorded on claim,
  Celery worker/task event heartbeat enabled (`worker_send_task_events`, `task_send_sent_event`),
  and beat tasks that requeue/fail documents stranded in `processing` after a worker crash
  (`STALE_CLAIM`). Orphan blob + stale `.part` GC runs under a Postgres advisory lock shared with
  upload commits (so a blob reused by an in-flight upload cannot be unlinked between snapshot and
  delete) and blob reuse refreshes the file mtime.
- LLM calls can be routed to a dedicated single-concurrency `llm` queue worker
  (`LL_LLM_QUEUE_ENABLED=true` in compose) with a bounded wait; if the queue/worker is unavailable
  the deterministic tier still completes (graceful `llm_queue_unavailable` fallback).
- Redis is best-effort for API reads/stats caching, SSE pub/sub, rate limiting and token
  revocation: when unavailable, cached reads fall back to Postgres, SSE publishes no-op, the
  limiter fails open and revocation degrades to stateless JWT expiry.
- `/metrics` (Prometheus text) exposes request count/latency histograms by route template, pipeline
  stage durations, OCR page counter, LLM call/latency, and job/document status gauges (queue depth).
  It requires `LL_METRICS_TOKEN` if set, otherwise any authenticated principal; disabled auth opens
  it for local development only.
- Benchmarks: `bash scripts/bench.sh` writes `eval/reports/perf-*.json` and renders/verifies
  `docs/BENCHMARKS.md` (measured numbers and reproduction commands).

## Residual risks / non-goals

- Single workspace: any authenticated user sees all documents (role checks only gate
  `/api/v1/admin/stats`; workspace-wide row-level access control is out of scope). API tokens are
  restricted by `read`/`write` scopes and cannot manage tokens, but a compromised token keeps those
  capabilities until revoked/expired.
- Tokens live in `localStorage` (XSS would require bypassing CSP/React escaping); a compromised
  browser session is equivalent to a stolen bearer token until expiry/revocation.
- Rate limiting is per token/IP buckets and fails open on Redis outage; it is not a DDoS shield.
- Refresh-token revocation state is in Redis (not durable across Redis loss): after an outage a
  rotated/revoked refresh token can work until its 7-day expiry unless Redis data persists.
- Local HTTP compose is for laptop use; TLS termination and secret rotation belong to a real
  deployment (out of scope per ADR-0004). nginx static-asset gzip is not enabled (API JSON is
  gzipped by middleware); the default bucket keys on the presented Bearer digest so a caller
  rotating junk Bearer headers on unauthenticated endpoints can avoid the 120/min bucket (they
  still receive 401/429 from auth/login rules); the web asset cache keeps up to 50 blob URLs until
  page unload.

## Verification commands

```bash
bash scripts/gates/task-gate.sh \
  "bash scripts/api_checks.sh" \
  "bash scripts/web_checks.sh" \
  "bash scripts/e2e.sh" \
  "bash scripts/auth_smoke.sh" \
  "bash scripts/bench.sh" \
  "bash scripts/alembic_check.sh"
```

Dedicated security tests: `apps/api/tests/test_security_auth.py`,
`test_security_observability.py`, `test_security_hardening.py`; web: `src/auth/session.test.ts`,
`src/api/client.test.ts`, `src/api/sse.test.ts`, `src/pages/settings/TokensCard.test.tsx`.
