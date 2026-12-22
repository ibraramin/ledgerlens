# Plan 6 — Security, reliability, performance hardening

- **Owner:** orchestrator · **Status:** draft (refine at session start) · **Est:** 4–5 h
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

## DoD
`task-gate.sh`: `ruff + mypy + pytest -q` incl. security suite; compose smoke with auth enabled
(login → token → upload → search); load test script runs and writes `eval/reports/perf-*.json`;
`docs/BENCHMARKS.md` exists with measured values matching artifacts. Exit 0.

## Acceptance
- All data endpoints auth-gated; no secret/PII in logs; rate limits enforced; hostile corpus handled.
- Failure scenarios end in structured `failed` + retryable job, never crash/hang; timeout bounded.
- Bench numbers recorded (p50/p95, pages/s, 1000-page wall time) with reproducible commands.
