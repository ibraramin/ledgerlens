# ADR-0007 — Windows Tier C native support (Phase 0: proposed NO-GO)

**Status:** proposed (2026-12-25) · **Owner:** orchestrator

## Context
LedgerLens is Linux-first: `docs/NORTH-STAR.md` pins the hardware hard constraint to Linux + RTX 3050
Laptop 4 GB VRAM, Plans 1–8 were verified on Linux, and `.github/workflows/ci.yml` runs
`ubuntu-latest` only (with `services:` containers for ParadeDB PG19 + Redis 7). The founder selected
**Tier C** (fully native Windows: native PostgreSQL + `pg_search` + `pgvector`, native Redis, native
Python/Celery workers, native llama.cpp CUDA, Windows CI) and deferred it pending feasibility work.
On 2026-12-25 the founder approved **Phase 0 only**: a research/spec pass with verification via
`windows-latest` CI (Plan 09, `docs/plans/09-windows-tierc.md`). Phase 0 fetched official sources on
2026-12-25 and made a read-only inventory of the repo's POSIX-only surface; no Windows runtime was
used (inspection-only verdicts).

## Decision
- **Do NOT proceed with Tier C as defined.** Phase 0 is **NO-GO for Tier C strict**.
- **Founder decision pending** between **Tier B** (Docker Desktop for DB/Redis/Celery + native
  `llama-server.exe`) and **Tier C-lite** (fully native but degraded: tsvector fallback without BM25,
  `pgvector` source build, Memurai Developer / community Redis, Celery solo with app-level deadlines
  instead of signal limits).
- **This ADR is proposed and supersedes nothing.** ADR-0003 (search/storage) and ADR-0004
  (frontend & public demo) are **not superseded**; ADR-0002 and ADR-0006 also remain in force. Any
  future accepted Windows ADR must state exactly which ADRs it amends.
- Phase 0 verdicts (details, citations and the local inventory are in Plan 09):

| # | Component | Verdict |
|---|---|---|
| 1 | ParadeDB / `pg_search` native Windows | **NOT VIABLE** — no native Windows install (docs list Docker/Postgres.app/Linux+macOS/K8s/Cloud); issue #2686 (compiling on Windows) still open; fallback per ADR-0003 = tsvector/pg_trgm/pgvector without BM25 |
| 2 | `pgvector` native Windows | **VIABLE-WITH-COST** — official native-Windows path is a source build (VS C++ tools, `nmake /F Makefile.win`, `PGROOT`, admin, PG 15+, no prebuilt Windows asset in pgvector releases; Docker/conda-forge exist but are outside fully-native Tier C) |
| 3 | Redis native Windows | **VIABLE-WITH-COST** — no current official Microsoft build; Memurai Developer free but dev/test only (10-day auto-shutdown, 10 client IPs, 50% RAM cap, no production), Enterprise paid; community `redis-windows/redis-windows` unofficial Apache-2.0 |
| 4 | Celery on Windows | **NOT VIABLE for current design** — Windows unsupported since Celery 4.x; solo pool is the documented fallback (threads unverified here); pool switch silently disables `soft_time_limit`/`max_tasks_per_child`; time limits need SIGUSR1/prefork; LedgerLens uses prefork + soft/hard signal limits (`celery_app.py` L10-11, L25-26; `SoftTimeLimitExceeded` in `pipeline/tasks.py` L21, L614) |
| 5 | llama.cpp Windows CUDA | **VIABLE** — official `bin-win-cuda-12.4`/`13.5-x64` zips + separate cudart DLL zips; CUDA 12.4 needs driver ≥551.61; 4 GB-VRAM fit unverified |
| 6 | GitHub `windows-latest` CI | **VIABLE-WITH-COST** — `services:`/job containers require Linux runners; image preinstalls PostgreSQL 17 + Chocolatey + Docker, no Redis; `pg_search` untestable; `pgvector` needs in-step `nmake` build |

## Alternatives considered
- **Tier C strict (rejected).** Blocked by verdicts 1 and 4 before any code change: `pg_search` has no
  native Windows install path, and Celery does not support Windows under the prefork/signal design
  the pipeline depends on. Forces a search-quality downgrade plus a rewritten timeout/scheduling model
  on top of two source/third-party builds — not "Tier C as defined".
- **Tier B — Docker Desktop for DB/Redis/Celery + native `llama-server.exe`.** Preserves `pg_search`
  BM25, Redis 7 parity, Celery prefork with soft/hard signal limits and beat, and the existing Linux
  CI. Costs: not fully native; depends on Docker Desktop availability/licensing (unverified); needs
  PowerShell ports of `scripts/setup_models.sh` / `scripts/start_llm.sh` (Ubuntu-CUDA tarballs,
  `setsid`, `LD_LIBRARY_PATH`) and Windows notes for `scripts/lib/ensure_env.sh`; Windows compose
  behaviour unverified.
- **Tier C-lite — fully native, degraded.** No Docker; search falls back to tsvector (ADR-0003 fallback
  already in `pipeline/search.py`, quality delta unverified), `pgvector` built from source, Redis via
  Memurai Developer (dev/test only) or unofficial community port, Celery solo pool (threads unverified) with app-level
  deadlines replacing signal limits (plus beat on Windows unverified), CI partial (no `services:`).
  Changes touch `celery_app.py`, `pipeline/tasks.py`, `ai/ocr.py`, `bench_ingest.py`,
  `apps/web/package.json` and scripts; result cannot claim Linux parity.
- **Stop / defer.** Take no Windows action before the 2026-12-27 deadline; keep the Linux/RTX 3050
  baseline and revisit post-submission. Lowest risk, but does not answer the founder's Windows ask.

## Consequences / risks
- **Nothing changes today:** Linux + Docker compose + `ubuntu-latest` CI remain the only supported,
  tested target. No code, CI, NORTH-STAR or state/handoff edits are made by Phase 0.
- **Deadline 2026-12-27:** any Windows implementation is post-baseline unless the founder explicitly
  reprioritizes.
- **Inspection-only verdicts:** all labels are documentation-derived (official sources 2026-12-25,
  Linux host); no Windows runtime or `windows-latest` run yet. The first implementation step must be a
  `windows-latest` CI smoke (candidate commands in Plan 09, NOT YET RUN) before any support claim.
- **Unverified flags:** CUDA 13.5 / RTX 3050 (4 GB) fit with Windows `llama-server.exe`; Redis 7
  parity in Windows ports (Lua rate limiter, pub/sub SSE, cache, Celery broker); Celery beat on
  Windows; `pgvector` build on `windows-latest`; Docker usage on Windows runners beyond `services:`;
  core FastAPI/web portability not exhaustively audited; Memurai Developer is dev/test only and
  cannot back a production claim.
- **Revisit triggers (future evidence):** native Windows `pg_search` support shipped (issue #2686
  closed / install docs list Windows); Celery Windows support or a LedgerLens design that drops
  prefork/signal limits; an official Microsoft/Redis-supported native Windows Redis (or parity-proven
  port); prebuilt `pgvector` Windows binaries; a search benchmark accepting tsvector-only quality.
- **NORTH-STAR:** if Windows becomes a hard requirement it extends beyond the founder-owned Linux /
  RTX 3050 hard constraint; amending `docs/NORTH-STAR.md` is founder-only.

## Sources (official, fetched 2026-12-25)
- https://www.paradedb.com/docs/start/install · https://github.com/paradedb/paradedb/issues/2686
- https://github.com/pgvector/pgvector#windows
- https://www.memurai.com/download · https://redis.io/tutorials/howtos/how-to-run-redis-on-windows-natively-with-memurai/ · https://docs.memurai.com/en/config-license
- https://docs.celeryq.dev/en/stable/faq.html#windows · https://docs.celeryq.dev/en/stable/userguide/workers.html#time-limits · https://docs.celeryq.dev/en/stable/userguide/concurrency/
- https://github.com/ggml-org/llama.cpp/releases · https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/index.html
- https://docs.github.com/en/actions/tutorials/use-containerized-services/create-postgresql-service-containers · https://github.com/actions/runner-images/blob/main/images/windows/Windows2025-Readme.md
