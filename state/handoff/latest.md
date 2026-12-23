# Session handoff — 2026-12-23 (P6 security, reliability & performance hardening)

## Objective (this session)
Execute Plan 6 on the existing LedgerLens repo: JWT/API-token auth + scopes + admin stats, rate
limits, upload/prompt-injection hardening, reliability (stale-claim recovery, orphan blob GC,
retries/timeouts, dedicated LLM queue, DB pool), observability (redacted JSON logs, Prometheus
/metrics), measured performance (`docs/BENCHMARKS.md` + `eval/reports/perf-*.json`), web real auth +
tokens UI + authenticated asset fetching, 6-command gate, screenshot gate, parallel review panel,
evidence — commit.

## Phase / plan
- Phase: **P6 — DONE** · Plan: `docs/plans/06-security-reliability-perf.md` (approved `d90d9d9`,
  panel resolutions recorded in-file)
- Spec: FR-4.6, §10 security, §11 perf/reliability, §12 tests · ADR-0001/0004
- Deadline 2026-12-27 · Repo `/home/shafin/projects/ledgerlens`, branch `main`, no remote.
- Next plan: `docs/plans/07-evaluation-benchmarks.md` (P7 evaluation).

## What shipped
- **Auth/security:** argon2id (`argon2-cffi`), HS256 access 15 min + refresh 7 d with atomic
  single-use rotation (Redis `SET NX` claim) and jti revocation; `/api/v1/auth/{login,refresh,logout,me}`;
  admin seed from `LL_ADMIN_EMAIL`/`LL_ADMIN_PASSWORD` rotating hash/role/active; secure-by-default
  `LL_AUTH_DISABLED=false` (tests bypass only in conftest); all data routers + SSE + assets +
  `/metrics` + docs/OpenAPI gated; API tokens `ll_<prefix>_<secret>` (SHA-256 at rest + prefix, shown
  once, list metadata, revoke, expiry, active cap) with enforced `read`/`write` scopes and barred from
  token management; admin-only `GET /api/v1/admin/stats` (403 for non-admin). No committed working
  secrets: `.env.example` blanks, compose requires `${LL_JWT_SECRET:?}`/`${LL_ADMIN_PASSWORD:?}`,
  `scripts/lib/ensure_env.sh` generates random per-machine values into gitignored `deploy/.env`.
- **Rate limiting:** Redis Lua sliding window — login 10/min trusted-IP only (`X-Real-IP` /
  right-most XFF; forged Bearer + spoofed left XFF ignored), upload 20/min, default 120/min;
  429 `RATE_LIMITED` + `Retry-After` + `X-RateLimit-*`; fail-open on Redis outage.
- **Hardening:** path-traversal/oversize/too-many-files tests; full-pipeline prompt-injection test
  with malicious mocked LLM proving evidence gate rejects invented values; API security headers +
  CORS allowlist; API JSON gzip (`GZipMiddleware`); nginx CSP `connect-src 'self' blob:`; Vite demo
  CSP `blob:`; `docs/SECURITY.md` (threat model, auth, tokens, scopes, limits, prompt-injection
  defense + AI disclosure, residual risks).
- **Reliability:** Celery acks_late/reject_on_worker_lost/prefetch 1, soft limit = document timeout,
  hard ≥ soft+60, worker event heartbeat + `Job.worker`; transient `OperationalError` retry with
  exponential backoff+jitter bounded by `max_attempts` (claim released to queued); soft timeout →
  `TIMEOUT`; beat reaper requeues/fails stale `processing` claims (`STALE_CLAIM`); orphan blob +
  `.part` GC under transaction-scoped Postgres advisory lock shared with upload phase 3 + blob-reuse
  mtime touch + lock-release regression test; dedicated single-concurrency `llm` queue (`worker-llm`,
  `LL_LLM_QUEUE_ENABLED=true`) with deterministic `llm_queue_unavailable` fallback; `worker-beat`
  service; configurable DB pool + 15 s statement timeout; Redis-down read degradation verified.
- **Observability:** structlog JSON logs with request_id contextvar + redaction (Bearer, API tokens,
  bare JWTs, secret keys) and `http_request` access lines; Prometheus `/metrics`
  (`LL_METRICS_TOKEN` or valid principal): request count/latency by route template, stage durations,
  OCR pages, LLM calls/latency, job/document status gauges.
- **Web:** real JWT login/refresh/logout (`src/auth/session.ts` single-flight + cross-tab winner
  preservation), `authorizedFetch` 401 refresh+retry, `useAssetUrl` authenticated fetch → `blob:`
  assets (PDF bytes passed to PDF.js; tokens never in URLs), Settings session card + functional API
  tokens card (create shown once, list Active/Revoked, revoke), live E2E real login + token
  create/revoke; demo snapshot keeps local-only stub.
- **Perf/tooling:** `scripts/bench.sh` + `bench_api.py` + `render_benchmarks.py` (`--report --check`
  validates `docs/BENCHMARKS.md` against merged report); `scripts/auth_smoke.sh`; `scripts/lib/
  {ensure_env,api_curl}.sh`; legacy smoke scripts + `build_demo_snapshot.py` auth-aware;
  `scripts/e2e.sh` p6 screenshot/log paths + rate limit off for UI load; `alembic_check.sh` gate cmd.

## Commits (this session)
- `d90d9d9` docs: refine and approve Plan 6
- `893d8ff` feat(api): auth, rate limiting, metrics, redacted logs, hardening
- `74b0e50` feat(api): reliability — stale-claim recovery, GC, retries/time limits, LLM queue, DB pool
- `d06ed67` feat(web): real JWT auth, authenticated assets, API tokens settings, E2E
- `97e781f` feat: auth smoke + bench harness + SECURITY.md + auth-aware scripts/PDF blob fix
- `cf2ca4c` docs: P6 evidence (verification, screenshot gate, benchmarks, perf artifact)
- `4dc7596` fix(security): panel R1/R2/Q1/Q2 fixes (scopes/admin stats/atomic refresh/seed rotation/
  trusted-IP limit/GC lock/cross-tab/gzip/generated secrets/evidence/check)
- `624fbd8` docs: P6 final evidence + CHANGELOG
- `1af8258` docs: clarify gzip scope + local DB credential wording
- `5dbf8bb` fix(reliability): transaction-scoped GC advisory lock + lock-release test + addendum
- `3beee27` docs: correct evidence gzip cell (Q1/Q2 follow-up)
- this docs/state close commit at tip

## Verification table (claim → evidence)
| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| Full 6-command gate | `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh" "bash scripts/e2e.sh" "bash scripts/auth_smoke.sh" "bash scripts/bench.sh" "bash scripts/alembic_check.sh"` → `/var/tmp/opencode/gates/gate-20261223-172506.log` | **PASS 6/6** (`--- PASS [6/6]`; console `GATE PASSED (6 command(s))`) |
| Backend checks | gate step 1 | ruff `All checks passed!`; mypy `Success: no issues found in 68 source files`; pytest **285 passed** (41.53 s) incl. 43 security/reliability/hardening tests + OpenAPI freshness |
| Web checks | gate step 2 `bash scripts/web_checks.sh` | `tsc --noEmit` clean; Vitest **26 files / 326 tests passed**; live + demo builds OK |
| E2E live + demo | gate step 3 `bash scripts/e2e.sh`; logs `/var/tmp/opencode/p6-e2e-live.log`, `/var/tmp/opencode/p6-e2e-demo.log` | live **10 passed** (25.2 s) — real JWT login, wrong-password rejection, token create shown once + revoke, authenticated PDF viewer; demo **1 passed** (15.9 s); **24 screenshots** `/var/tmp/opencode/shots/p6/` |
| Auth smoke | gate step 4 `bash scripts/auth_smoke.sh` | fresh auth-enabled compose: public probes, 401 matrix (documents/search/jobs/stats/me/metrics/docs/openapi/POST documents/SSE), invalid login 401, JWT login, refresh rotation + replay 401, token create/list/upload/search, metrics 401/200 no leak, login 429 + Retry-After, revoke 401, logout access+refresh 401 → `AUTH-SMOKE OK` |
| Benchmarks | gate step 5 `bash scripts/bench.sh`; artifact `eval/reports/perf-20261223-172908.json`; `docs/BENCHMARKS.md` | `BENCH OK`; 1000-page API **3.42 s** (292.8 p/s; processing_ms 3132); pipeline parse 1.509 / parse+extract 2.787 s; OCR warm **1.36 p/s** (cold 0.974; earlier committed runs 2.101/2.092, median 2.09); API p95 docs 73.11 / detail 61.94 / stats 197.94 / search 83.62/73.61/96.78 ms; upload ack p95 20.06 ms; 0 errors; `--report --check` verified doc against merged report |
| Alembic | gate step 6 `bash scripts/alembic_check.sh` | `alembic upgrade head` + `alembic check` → PASS, no drift; no new migration (users/api_tokens pre-existing) |
| Post-panel GC lock fix | `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/auth_smoke.sh"` → `/var/tmp/opencode/gates/gate-20261223-173445.log` | **PASS 2/2** — ruff/mypy clean, pytest **286 passed** (new `test_gc_releases_advisory_lock_on_error`), `AUTH-SMOKE OK`; full 6/6 gate was on code tip `4dc7596`, this fix touches `pipeline/recovery.py` + test only |
| Screenshot gate | `docs/evidence/p6/SCREENSHOT-REVIEW.md`; `@observer` reviewed 24 PNGs in `/var/tmp/opencode/shots/p6/` | **PASS** — 01-login real-auth notice; 13-settings-dark session + API tokens card with active token row + Revoke; 05 PDF rendered with evidence overlay; all pages + demo unchanged; P2 nits only (status truncation, small preview thumb, truncated reconcile title, footer “Preview build”) |
| Review panel | `docs/evidence/p6/VERIFICATION.md` → Review panel | Round 1: R1/R2/Q1/Q2 CHANGES_REQUESTED (rate-limit spoof bypass, refresh rotation race, unenforced token scopes, non-rotating seed, GC/upload race, cross-tab wipe, committed default creds, admin stats/gzip/heartbeat/alembic gaps, evidence numbers/SSE/`--check`) → fixed `4dc7596` + `1af8258` + `5dbf8bb` + `3beee27` → Round 2/3: **R1 APPROVED, R2 APPROVED, R3 APPROVED** (GC xact lock leak fix), **R4 APPROVED**, **Q1 APPROVED, Q2 APPROVED, Q3 APPROVED, Q4 APPROVED**; zero unresolved blocking findings |
| Holds honored | `git remote -v` empty; `git ls-files` no `.env`/datasets/models/dist; `deploy/.env` gitignored + generated by `ensure_env.sh`; demo assets 17 own fixtures; one plan (P6) | clean |
| Stack state | compose down | no ledgerlens containers running |

## Open risks / follow-ups
- P6 residuals (non-blocking): tokens in localStorage (XSS residual); single workspace (role only
  gates `/admin/stats`); refresh revocation state Redis-only; limiter fails open on Redis outage and
  default bucket keys presented Bearer digest; asset cache bounded 50 (no revoke until unload);
  nginx static gzip not enabled (API JSON gzip only); GC holds advisory lock during filesystem scan;
  worker crash reaper validated by eager/unit tests not a live worker kill; legacy smoke scripts
  auth-aware but not re-run in P6 gate; OCR variance 1.36–2.10 p/s across runs (goal ≥2; median 2.09).
- P7 needs real-model evaluation: Qwen3-4B accuracy (incl. degraded scans), validation
  detection/FPR, reconciliation P/R, expanded search MRR/nDCG, controlled 1000-page + OCR benchmark;
  P4/P5 residuals (first rerank ~12 s lazy load, rank cursor under writes, ts_rank vs BM25, greedy
  matching, demo limits, screenshot P2 nits).
- Pending founder confirmations unchanged: north-star draft, repo name `ibraramin/ledgerlens`,
  walkthrough recording method, optional hosted backend (P8).
- Compose stack down; llama-server stopped.

## Next actions
1. Fresh session: read `state/session-state.json`, this handoff, `docs/activeContext.md`,
   `docs/plans/07-evaluation-benchmarks.md`, `docs/NORTH-STAR.md`; run alignment check (counter 5).
2. **P7 evaluation** (`docs/plans/07-evaluation-benchmarks.md`): harness + public/synthetic datasets
   (CORD/SROIE/InvoiceOCR-Synth/ConfBench + own synthetic + degraded + prompt-injection docs),
   metrics (field F1/hallucination rate, validation detection/FPR, reconciliation P/R, search
   MRR/nDCG, 1000-page + OCR throughput), reports (`EVALUATION.md`/`BENCHMARKS.md` updates).
   Auth-aware scripts available: `scripts/lib/ensure_env.sh`, API tokens / `auth_smoke` patterns.
3. Then P8 delivery (README, architecture/DB docs, EVAL/BENCHMARKS reports, AI disclosure/prompts,
   walkthrough video, public GitHub repo + Pages demo).

## Uncommitted files
- none (close commit at tip).

## Next session signposts
- Branch/tip: `main@<close commit>` (parent `3beee27`; code tip `4dc7596`, GC fix `5dbf8bb`)
- State: `state/session-state.json` (phase `P6-complete`, decisions/open_risks/next_actions/artifacts appended)
- Handoff: `state/handoff/latest.md` · Context: `docs/activeContext.md`
- Plan next: `docs/plans/07-evaluation-benchmarks.md` · Spec: `docs/specs/001-ledgerlens.md` · ADRs: `docs/adr/` · North star: `docs/NORTH-STAR.md`
- Evidence: `docs/evidence/p6/{VERIFICATION,SCREENSHOT-REVIEW}.md`; gate logs
  `/var/tmp/opencode/gates/gate-20261223-{172506,173445}.log`; screenshots `/var/tmp/opencode/shots/p6/`
  (24); bench `eval/reports/perf-20261223-{170528,171452,172908}.json` + `docs/BENCHMARKS.md`;
  `docs/SECURITY.md`; e2e logs `/var/tmp/opencode/p6-e2e-{live,demo}.log`.
- First action: fresh session → **Plan 7**: read handoff + plan 07 + north star, run alignment check, present refined plan at Approve gate (weakest assumption + alternative, blast radius, runnable DoD) and wait for go-ahead.
- Holds: no GitHub push before P8; never commit datasets/secrets/models; one plan per session; compose stack down; `deploy/.env` holds locally generated secrets (gitignored).
