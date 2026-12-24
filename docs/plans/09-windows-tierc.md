# Plan 9 — Windows Tier C native support (Phase 0: feasibility research)

- **Owner:** orchestrator · **Status:** Phase 0 DONE (2026-12-25) — founder-approved **Phase 0 only**; verification via `windows-latest` CI · **Est:** Phase 0 research only
- **North-star link:** Windows support extends beyond the founder-owned North-star hard constraint
  (Linux, RTX 3050 Laptop 4 GB VRAM — `docs/NORTH-STAR.md` §Hard constraints). **Amending
  `docs/NORTH-STAR.md` is founder-only** and is not done by this plan.
- **Spec refs:** `docs/adr/0007-windows-tierc-native-support.md` (proposed), ADR-0003 (search/storage;
  **not superseded**), ADR-0002 (local AI models), ADR-0006 (OCR/provider seam).

## Scope

- **This phase = research/spec only. NO code changes** — no app, script, compose, CI, NORTH-STAR, or
  `state/`/`handoff` edits. Deliverables are this plan, ADR-0007 (proposed), and one CHANGELOG bullet.
- **Verdicts are documentation-derived**: official sources fetched 2026-12-25 (cited inline below) on a
  Linux host. No Windows machine and no Windows CI run was used in Phase 0 ("inspection-only
  labelling"); runtime verification is the candidate `windows-latest` CI job (NOT YET RUN).
- **Tier definitions under evaluation:**
  - **Tier C strict** — fully native Windows: native PostgreSQL + `pg_search` + `pgvector`, native
    Redis, native Python/Celery workers, native `llama-server.exe` (CUDA), Windows CI.
  - **Tier B** — Docker Desktop for DB/Redis/Celery + native `llama-server.exe`.
  - **Tier C-lite** — fully native but degraded (fallbacks below).

## Verdicts (official sources, researched 2026-12-25)

| # | Component | Verdict | Evidence (from source) | Source |
|---|---|---|---|---|
| 1 | ParadeDB / `pg_search` native Windows | **NOT VIABLE** | Install docs offer Docker, Postgres.app, Linux+macOS binaries, Kubernetes, ParadeDB Cloud only — no native Windows install path; upstream issue #2686 (compiling `pg_search` on Windows) is still open. Fallback per ADR-0003: `tsvector`/`pg_trgm`/`pgvector` without BM25. | https://www.paradedb.com/docs/start/install · https://github.com/paradedb/paradedb/issues/2686 |
| 2 | `pgvector` native Windows | **VIABLE-WITH-COST** | Official native-Windows path is a source build: Visual Studio C++ tools, `nmake /F Makefile.win`, `PGROOT`, admin rights; PostgreSQL 15+; no prebuilt Windows asset in pgvector releases (Docker/conda-forge exist but are outside fully-native Tier C). | https://github.com/pgvector/pgvector#windows |
| 3 | Redis native Windows | **VIABLE-WITH-COST** | No current official Microsoft build (`microsoftarchive/redis` archived 2019; `microsoft/redis-windows` does not exist). Redis Inc. points to Memurai: Developer Edition free but dev/test only (10-day uptime auto-shutdown, 10 client IPs, 50% RAM cap, no production), Enterprise paid. Community `redis-windows/redis-windows` is unofficial Apache-2.0. | https://www.memurai.com/download · https://redis.io/tutorials/howtos/how-to-run-redis-on-windows-natively-with-memurai/ · https://docs.memurai.com/en/config-license |
| 4 | Celery on Windows | **NOT VIABLE for current design** | Official FAQ: Windows unsupported since Celery 4.x ("may still work"); solo pool is the documented fallback (threads pool not fully verified here); switching pool silently disables `soft_time_limit`/`max_tasks_per_child`; time limits need SIGUSR1/prefork, unavailable on Windows. LedgerLens relies on prefork + soft/hard task time limits (`apps/api/ledgerlens/celery_app.py` L10-11, L25-26; `SoftTimeLimitExceeded` handling in `apps/api/ledgerlens/pipeline/tasks.py` L21, L614). | https://docs.celeryq.dev/en/stable/faq.html#windows · https://docs.celeryq.dev/en/stable/userguide/workers.html#time-limits · https://docs.celeryq.dev/en/stable/userguide/concurrency/ |
| 5 | llama.cpp Windows CUDA | **VIABLE** | Official releases ship `bin-win-cuda-12.4`/`13.5-x64` zips + separate `cudart` DLL zips; CUDA 12.4 needs driver ≥551.61. 4 GB-VRAM fit is unverified (tuning flags exist; no official minimum table). | https://github.com/ggml-org/llama.cpp/releases · https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/index.html |
| 6 | GitHub `windows-latest` CI | **VIABLE-WITH-COST** | `services:`/job containers require Linux runners. `windows-latest` (Server 2025 image) preinstalls PostgreSQL 17 + Chocolatey + Docker, no Redis; `pg_search` is untestable there; `pgvector` needs an in-step `nmake` build. | https://docs.github.com/en/actions/tutorials/use-containerized-services/create-postgresql-service-containers · https://github.com/actions/runner-images/blob/main/images/windows/Windows2025-Readme.md |

## Local inventory (read-only repo recon, 2026-12-25)

- **POSIX-only surface:**
  - `Makefile` recipes and `scripts/*.sh` / `scripts/lib/*.sh` (bash; e.g. `scripts/lib/ensure_env.sh`
    uses `sed -n`, optional `openssl` with a python fallback, `chmod 600`; `scripts/start_llm.sh`
    uses `setsid` and `LD_LIBRARY_PATH`; `scripts/setup_models.sh` downloads Ubuntu-CUDA
    `bin-ubuntu-cuda-*` tarballs with `tar -xzf`/`sha256sum`/`find -perm`).
  - `/var/tmp/opencode` default paths across scripts (`start_llm.sh`, `eval.sh`, `walkthrough.sh`,
    `bench.sh`, `bench_api.py`, `bench_ingest.py`, `e2e.sh`, `web_checks.sh`, `task-gate.sh`, smoke
    scripts).
  - `apps/web/package.json`: POSIX env prefix (`VITE_DEMO=true tsc --noEmit && VITE_DEMO=true vite build`
    in `build:demo`; `preview:demo`) and `rm -rf dist dist-demo` (`clean`).
- **Python-side blockers:**
  - `apps/api/ledgerlens/celery_app.py` — task soft/hard time limits (signal-based under prefork) +
    beat schedule (`recover-stale-claims`, `gc-orphan-blobs`), `acks_late`, `reject_on_worker_lost`.
  - `apps/api/ledgerlens/ai/ocr.py` — `mp.get_context("spawn")` page pool (L460-461) and
    daemon-process guard that falls back to the in-process watchdog path (L944-951).
  - `scripts/bench_ingest.py` — POSIX-only `resource.getrusage` (L13, L129-130).
- **Portable (not exhaustively audited — needs review on a Windows host):** core FastAPI app
  (`apps/api/ledgerlens/**`), SQLAlchemy/Alembic migrations (`apps/api/migrations/**`), React/Vite web
  sources (`apps/web/src/**`).
- **CI:** `.github/workflows/ci.yml` — both jobs `runs-on: ubuntu-latest`; backend uses `services:`
  containers `paradedb/paradedb:0.28.3-pg19` (port 5433) and `redis:7-alpine` (port 6380).
- **Search fallback already in code (Tier C-lite impact = quality, not a hard blocker):**
  `apps/api/ledgerlens/pipeline/search.py` checks `pg_extension` for `pg_search` (L261) and falls back
  to `websearch_to_tsquery` / `tsvector` (L282, L412-439, `backend="tsvector"`); migration
  `b3c4d5e6f7a8` guards `pg_search` creation with a `pg_available_extensions` check (L24-38, L202).
  No committed benchmark isolating tsvector-only vs BM25 search quality was found — **unverified**.
- **Redis consumers to keep at parity:** Lua rate limiter (`apps/api/ledgerlens/rate_limit.py`),
  pub/sub SSE (`apps/api/ledgerlens/events.py`), cache (`apps/api/ledgerlens/cache.py`), Celery
  broker/result backend.

## Go / No-Go recommendation

**NO-GO for Tier C strict.** Two hard blockers make the "as defined" target unshippable on native
Windows: `pg_search` has no native Windows install (verdict 1) and Celery officially does not support
Windows under the prefork + signal time-limit design LedgerLens depends on (verdict 4). Founder
decision pending between:

### Tier B — Docker Desktop for DB/Redis/Celery + native `llama-server.exe`

- **Preserves:** `pg_search` BM25, Redis 7 parity (container image), Celery prefork with soft/hard
  signal limits and beat, existing Ubuntu CI.
- **Trade-offs:** not "fully native"; requires Docker Desktop on Windows (install/licensing
  assumptions **unverified** in Phase 0); still needs PowerShell ports for model download and
  `llama-server` start/stop (no `setsid`/`LD_LIBRARY_PATH`); Windows compose behaviour **unverified**.
- **Would change the recommendation if:** Docker Desktop is confirmed acceptable on the target host
  and compose + native `llama-server.exe` are verified there; or a fully native path becomes required.
- **Not for Tier B to win on:** "no Docker on Windows" if that is a founder hard requirement.

### Tier C-lite — fully native, degraded

- **Preserves:** native Windows install; no Docker required.
- **Trade-offs:** search loses BM25 (tsvector fallback per ADR-0003; search-quality delta
  **unverified**); `pgvector` source build (VS C++ tools, `nmake`, `PGROOT`, admin);
  Redis = Memurai Developer (dev/test only: 10-day auto-shutdown, 10 client IPs, 50% RAM cap, no
  production; Enterprise paid) or unofficial community `redis-windows/redis-windows` (Apache-2.0;
  Redis-7 parity **unverified**); Celery solo/threads with app-level deadlines replacing
  `soft_time_limit`/`time_limit` + `SoftTimeLimitExceeded` semantics (signal limits only work on
  prefork/SIGUSR1); `celery beat` on Windows **unverified**; CI only partial (no `services:` on
  Windows runners, `pg_search` untestable, `pgvector` built in-step).
- **Would change the recommendation if:** a search benchmark shows tsvector-only quality is
  acceptable; the Redis port passes the full suite including Lua rate limiter + pub/sub; app-level
  deadlines are proven equivalent (including worker-crash/timeout paths); beat runs on Windows.
- **Not for Tier C-lite to win on:** parity with the Linux production claim, if the founder will not
  accept a degraded/dev-only Windows target.

**Stop / defer** is also on the table (see ADR-0007): take no Windows action before the 2026-12-27
deadline and keep the Linux/RTX 3050 baseline untouched.

## Follow-on phases — Tier B (candidate only; NOT approved, NOT started)

- **B1 — docs + env:** add `docs/WINDOWS.md` (Prerequisites: Docker Desktop; run existing
  `deploy/docker-compose.yml`; native `llama-server.exe`; troubleshooting); link from `README.md`;
  add Windows notes to `deploy/.env.example`; update `docs/TESTING.md` CI section.
- **B2 — native llama.cpp on Windows:** add `scripts/setup_models.ps1` (mirrors
  `scripts/setup_models.sh`: download `llama-*-bin-win-cuda-{12.4,13.5}-x64.zip` + matching `cudart`
  zip, sha256 pinning, extract, record server path) and `scripts/start_llm.ps1` (replaces `setsid`/
  `LD_LIBRARY_PATH`/`kill -0` with PowerShell `Start-Process`, cudart DLL path, `%TEMP%`-based PID/log
  paths); keep bash scripts as the Linux path.
- **B3 — compose + env on Windows:** verify `deploy/docker-compose.yml` under Docker Desktop
  (volumes, healthchecks, ports); document Git Bash or a PowerShell equivalent for
  `scripts/lib/ensure_env.sh` (secrets generation), or invoke compose with a generated `.env`.
- **B4 — web scripts:** either document that `npm run build:demo`/`preview:demo`/`clean` require
  Git Bash, or replace env-prefix/`rm -rf` in `apps/web/package.json` with `cross-env`/`rimraf`
  (touch `apps/web/package.json`, `apps/web/package-lock.json`).
- **B5 — CI candidate:** add a `windows` job in `.github/workflows/ci.yml` that exercises the Tier B
  path (see DoD candidates below) — note `windows-latest` Docker runs Windows containers only
  (runner-images README), so Linux compose images likely cannot run there; Tier B runtime
  verification may need a founder Windows host with Docker Desktop instead. Keep Linux jobs unchanged.
- **B6 — verification + close:** run the candidate commands on the chosen Windows verification host,
  capture evidence, update ADR-0007 to accepted, CHANGELOG, docs.

## Follow-on phases — Tier C-lite (candidate only; NOT approved, NOT started)

- **C1 — search fallback:** rely on existing `pipeline/search.py` tsvector fallback (remove/guard
  BM25 expectations for Windows; `apps/api/ledgerlens/pipeline/search.py`,
  `apps/api/migrations/versions/b3c4d5e6f7a8_plan4_data_search_reconcile.py`,
  `apps/api/tests/test_search_api.py`); benchmark tsvector-only vs BM25 and record in
  `docs/EVALUATION.md`.
- **C2 — PostgreSQL + pgvector setup:** add `scripts/setup_db_windows.ps1` (PostgreSQL 15+;
  clone/build `pgvector` with VS C++ tools: `nmake /F Makefile.win`, `PGROOT`, admin shell; create
  extensions `vector`/`pg_trgm`; run Alembic); document admin requirement.
- **C3 — Redis on Windows:** add `scripts/setup_redis_windows.ps1` (document Memurai Developer limits
  prominently — dev/test only, 10-day auto-shutdown, 10 client IPs, 50% RAM cap — or the unofficial
  community port); verify Lua rate limiter, pub/sub SSE, cache, Celery broker/backend.
- **C4 — Celery Windows mode:** worker with solo pool (threads pool unverified here); replace signal-based task limits with
  app-level deadlines (touch `apps/api/ledgerlens/celery_app.py`,
  `apps/api/ledgerlens/pipeline/tasks.py` `SoftTimeLimitExceeded`/deadline paths,
  `apps/api/tests/test_security_reliability.py` time-limit tests); keep beat schedule working or
  document a Windows-safe scheduler (`recover-stale-claims`, `gc-orphan-blobs`); review
  `apps/api/ledgerlens/ai/ocr.py` spawn pool/daemon guard behaviour on Windows.
- **C5 — scripts/web portability:** PowerShell equivalents for the needed `Makefile` targets and
  `scripts/*.sh`; replace `/var/tmp/opencode` defaults with env-overridable temp paths; port
  `ensure_env.sh` (chmod/openssl); port `scripts/bench_ingest.py` off `resource.getrusage`; replace
  `apps/web/package.json` POSIX env prefix/`rm -rf` (`cross-env`, `rimraf`).
- **C6 — CI candidate:** add a `windows` job in `.github/workflows/ci.yml` (no `services:`; build
  pgvector in-step on preinstalled PG 17; start Redis manually; skip `pg_search`-only assertions).
- **C7 — verification + close:** run on `windows-latest`, record caveats, update ADR-0007, CHANGELOG.

## DoD (runnable) — Phase 0

```bash
test -f docs/plans/09-windows-tierc.md
test -f docs/adr/0007-windows-tierc-native-support.md
grep -c 'https://' docs/plans/09-windows-tierc.md      # source URLs present (count check only; per-source presence verified manually against lines 27-32)
grep -q '## \[Unreleased\]' CHANGELOG.md && grep -q '09-windows-tierc' CHANGELOG.md
bash scripts/delivery_check.sh --local                 # expected exit 0
```

Expected exit 0 for every command. No implementation/test-suite run in Phase 0.

### Candidate DoD commands — future `windows-latest` CI job (NOT YET RUN)

```yaml
# .github/workflows/ci.yml — candidate only, NOT YET RUN (requires founder choice + Phase 1+ work)
# runs-on: windows-latest  (no services:/job containers — unsupported on Windows runners)
```

```powershell
# Tier B candidate (NOT YET RUN) — Docker Desktop path + native llama.cpp:
#   NOTE: windows-latest Docker runs Windows containers only (runner-images README) — Linux compose
#   images likely cannot run there; this candidate assumes a founder Windows host with Docker Desktop.
docker compose -f deploy/docker-compose.yml up -d --wait
cd apps/api; uv run ruff check .; uv run mypy ledgerlens; uv run pytest -q
cd apps/web; npm ci; npm run typecheck; npm run test -- --run; npm run build   # shell: bash for VITE_DEMO scripts
# Tier C-lite candidate (NOT YET RUN) — postgres 17 preinstalled, pgvector in-step build:
#   nmake /F Makefile.win (VS C++ tools, PGROOT) + start Redis manually (not preinstalled)
cd apps/api; uv run pytest -q   # with pg_search-dependent tests skipped; tsvector backend expected
```

## Weakest assumption / alternative

- **Weakest:** official-source verdicts from 2026-12-25 reflect actual Windows runtime behaviour of
  these components (and of LedgerLens on Windows). Not tested here; every verdict is inspection-only.
  Mitigation: the first implementation phase must be a `windows-latest` CI smoke (NOT YET RUN) before
  any doc claim of Windows support.
- **Alternative rejected:** jump straight to implementing Tier C strict — blocked by verdicts 1 and 4
  before any code is written.

## Blast radius / revert

- **Touches (Phase 0):** `docs/plans/09-windows-tierc.md`, `docs/adr/0007-windows-tierc-native-support.md`,
  `CHANGELOG.md` (Unreleased bullet only). **Risk tier: R1** (local docs, reversible). No code, CI,
  compose, NORTH-STAR or state/handoff edits.
- **Revert:** `git checkout -- CHANGELOG.md && rm docs/plans/09-windows-tierc.md docs/adr/0007-windows-tierc-native-support.md`.

## Risks

- **Deadline 2026-12-27** (NORTH-STAR): Windows support is post-baseline work; no implementation is
  scheduled by this plan.
- **Inspection-only labelling from a Linux host:** no Windows execution, no `windows-latest` run in
  Phase 0; all verdicts are documentation-derived and unverified at runtime.
- **Unverified flags:**
  - CUDA 13.5 / RTX 3050 (4 GB VRAM) coverage with Windows `llama-server.exe` builds — no official
    minimum table; `setup_models.sh` today pins Ubuntu-CUDA tarballs only.
  - Redis 7 parity in Windows ports (Memurai Developer/Enterprise version parity; community
    `redis-windows/redis-windows` parity/maintenance) — LedgerLens needs Lua (rate limiter), pub/sub
    (SSE), cache, Celery broker.
  - Celery beat on Windows — official status unverified; beat drives stale-claim recovery + orphan GC.
  - `pgvector` build on `windows-latest` (preinstalled PostgreSQL 17 + VS/nmake) — unrun; build
    flags/time unverified.
  - Windows runner Docker usage beyond `services:` (manual `docker run` for Redis) — unverified;
    `windows-latest` Docker runs Windows containers only (runner-images README), so the Tier B Linux
    compose stack likely cannot be exercised there at all.
  - Core FastAPI/web portability not exhaustively audited; `bench_ingest.py` uses POSIX-only
    `resource`; `delivery_check.sh --local` compatibility on Windows unverified.
  - Memurai Developer Edition is dev/test only (auto-shutdown, client-IP/RAM caps) — cannot back a
    production Windows claim.
