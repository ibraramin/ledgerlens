# Active Context (rolling memory)

## Current task
**P6 security/reliability/perf DONE** — full 6-command gate **PASS 6/6**
(`/var/tmp/opencode/gates/gate-20261223-172506.log`: api **285 tests** ruff/mypy clean 68 files,
web **26 files · 326 tests** + live/demo builds, live Playwright **10 passed** + demo **1 passed**
with **24 screenshots** `/var/tmp/opencode/shots/p6/` observer **PASS**, `AUTH-SMOKE OK`,
`BENCH OK` `eval/reports/perf-20261223-172908.json` + `docs/BENCHMARKS.md`, `alembic check` clean).
Post-panel GC xact-lock fix (`5dbf8bb`) re-gated: `gate-20261223-173445.log` **PASS 2/2**
(**286 API tests**, `AUTH-SMOKE OK`). Parallel review panel Round 1 all four lanes
CHANGES_REQUESTED → fixed (`4dc7596` + docs/GC commits) → R1/R2/R3/R4 + Q1/Q2/Q3/Q4 **APPROVED**,
zero unresolved blocking findings. **Next: P7 evaluation.**

## Project
- Repo: `/home/shafin/projects/ledgerlens` (main, no remote) · Brief: `docs/brief/Ai Engineer Task 1.3.pdf`
- Deadline: **2026-12-27** · North star: `docs/NORTH-STAR.md` · Spec: `docs/specs/001-ledgerlens.md`
- Master roadmap: `docs/plans/00-master-roadmap.md` · Completed plan: `docs/plans/06-security-reliability-perf.md`
  · Next plan: `docs/plans/07-evaluation-benchmarks.md`
- Security model: `docs/SECURITY.md` · Benchmarks: `docs/BENCHMARKS.md`

## Recent decisions (latest first; full list in state/session-state.json)
- 2026-12-23 (P6): **Auth** — argon2id passwords, HS256 access 15 min + refresh 7 d (single-use
  atomic Redis `SET NX` claim + jti revocation), login/refresh/logout/me, admin seed rotates env
  password/role/active; secure-by-default (`LL_AUTH_DISABLED=false`), tests bypass only via conftest;
  all data routers/SSE/assets/metrics/docs gated except `/health`, `/ready`, `/system/info`,
  `/auth/login`, `/auth/refresh`. API tokens `ll_<prefix>_<secret>` SHA-256 at rest + prefix, shown
  once, revoke; read/write scopes enforced; tokens cannot manage tokens; `/api/v1/admin/stats` 403
  for non-admin. No committed working secrets: `scripts/lib/ensure_env.sh` generates random secrets
  into gitignored `deploy/.env`; compose requires them.
- 2026-12-23 (P6): **Web** — real JWT login/refresh/logout (`src/auth/session.ts`, single-flight,
  cross-tab winner preservation), 401 refresh+retry in `authorizedFetch`, protected asset fetch →
  blob URL (`useAssetUrl`, PDF bytes to PDF.js), Settings session + functional API tokens card
  (create shown once/list/revoke), E2E real login + token revoke; demo snapshot keeps local stub.
- 2026-12-23 (P6): **Rate limits** — Redis Lua sliding window: login 10/min trusted-IP only
  (`X-Real-IP`/right-most XFF), upload 20/min, default 120/min; 429 `RATE_LIMITED` + `Retry-After`
  + `X-RateLimit-*`; fail-open on Redis outage.
- 2026-12-23 (P6): **Reliability** — Celery acks_late/reject_on_worker_lost/prefetch 1, soft limit
  = timeout, hard ≥ soft+60, worker event heartbeat + `Job.worker`; transient `OperationalError` retry
  with backoff+jitter bounded by max_attempts; `SoftTimeLimitExceeded` → `TIMEOUT`; beat reaper
  stale-claim recovery (`processing` lease → requeue or `STALE_CLAIM`); orphan blob/`.part` GC under
  transaction-scoped Postgres advisory lock shared with upload phase 3 + mtime touch on reuse;
  dedicated single-concurrency `llm` queue (`worker-llm`) with `llm_queue_unavailable` deterministic
  fallback; DB pool + 15 s statement timeout; Redis-down read degradation.
- 2026-12-23 (P6): **Observability** — structlog JSON logs with request_id + redaction (Bearer, API
  tokens, bare JWTs, secret keys), `http_request` access lines; Prometheus `/metrics`
  (`LL_METRICS_TOKEN` or authenticated principal): request count/latency, stage durations, OCR pages,
  LLM calls/latency, job/document gauges; API security headers + CORS allowlist; GZipMiddleware for
  API JSON (nginx static gzip documented residual).
- 2026-12-23 (P6): **Bench** — `scripts/bench.sh` + `bench_api.py` + `render_benchmarks.py`:
  final artifact `perf-20261223-172908.json` → 1000-page digital API **3.42 s** (292.8 pages/s),
  pipeline parse 1.509 / parse+extract 2.787 s, OCR warm **1.36 p/s** (cold 0.974; earlier committed
  runs 2.101 / 2.092; host-load variance, median 2.09), API p95 docs 73.11 / detail 61.94 / stats
  197.94 / search keyword 83.62 / semantic 73.61 / hybrid 96.78 ms, upload ack p95 20.06 ms, 0 errors.
- 2026-12-23 (P6 panel): Round-1 blockers fixed in `4dc7596` (+ `1af8258` docs, `5dbf8bb` GC xact
  lock, `3beee27` evidence cell); Round 2/3 final verdicts all APPROVED (R1–R4, Q1–Q4).
- Earlier (P1–P5): see `state/session-state.json` decisions (walking skeleton, ingestion/OCR, LLM
  tier/fusion/validation, schema/indexing/search/reconcile/exports/stats/jobs/SSE, frontend + demo
  snapshot).

## In progress
- None — P6 closed; compose stack down; no remote (no push before P8).

## Next (in order)
1. **P7 evaluation** (`docs/plans/07-evaluation-benchmarks.md`) in a fresh session: harness +
   Qwen accuracy on public/synthetic corpus, validation detection/FPR, reconciliation
   precision/recall, expanded search MRR/nDCG, synthetic degraded corpus incl. prompt-injection docs,
   controlled 1000-page stress + OCR throughput; write EVALUATION/BENCHMARK reports. Use auth-aware
   scripts (`ensure_env.sh` / API token) for API-driven eval.
2. P8 delivery (README, architecture/DB schema docs, EVAL/BENCHMARKS reports, AI disclosure/prompts,
   walkthrough video, GitHub repo + Pages demo). Pending founder confirmations: north-star draft,
   repo name `ibraramin/ledgerlens`, walkthrough recording method, optional hosted backend.

## Blockers / holds
- None blocking P7. Holds: no GitHub push until P8; never commit datasets/secrets/models; one plan
  per session. Compose stack down.
- P6 residuals: localStorage tokens (XSS residual); single workspace (role gates only admin stats);
  refresh revocation state Redis-only; limiter fail-open + default bucket keys on presented Bearer
  digest; asset URL cache bounded 50 (no revoke until unload); nginx static gzip not enabled; GC lock
  held across filesystem scan; worker crash reaper validated by eager/unit tests not live kill;
  legacy smoke scripts auth-aware but not re-run in P6 gate; OCR variance (1.36–2.10 p/s).
- P4/P5 residuals for P7/P8: first rerank lazy load ~12 s; rank cursor under writes; canonical
  ts_rank vs BM25 scale; greedy line-item matching; auto-match target reuse; demo limitations; P2
  screenshot nits; login footer still says “Preview build”.
