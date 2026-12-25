# Windows (Tier B) — UNVERIFIED candidate guide

> **Status: Tier B is UNVERIFIED on a real Windows host.** This document was authored on
> 2026-12-26 from a Linux host, by inspecting the repository only (no Windows machine, no Windows
> CI run, no Windows runtime was used). No PowerShell AST parse check has succeeded either: `pwsh`
> was unavailable on the Linux authoring host, and a 2026-12-26 Wine/Bottles attempt (Bottles 67.12 +
> plain Wine 11.23, pwsh 7.7.1 / .NET 11) was **BLOCKED** — `pwsh.exe` failed to start
> (`System.Runtime.dll` load failure under Wine; hang under Bottles), so no script was parsed or
> executed (logs: `/var/tmp/opencode/tierb-wine/REPORT.md`, local-only, not committed);
> the `.ps1` scripts are text-mirrored from the `.sh`
> originals and are labelled unverified. Runtime verification (Plan 09 `B3`/`B6`) is **pending a
> founder Windows host** with Docker Desktop. **Linux + Docker remains the only verified target
> today** — nothing here changes that claim. See
> [`docs/plans/09-windows-tierc.md`](plans/09-windows-tierc.md) (B1–B6) and
> [`docs/adr/0007-windows-tierc-native-support.md`](adr/0007-windows-tierc-native-support.md)
> (proposed).
>
> **Tier B architecture:** Docker Desktop runs the existing Linux service containers
> (`deploy/docker-compose.yml` — db, redis, api, worker, worker-llm, worker-beat, web) and the local
> LLM runs **natively** on Windows as `llama-server.exe` (CUDA). This is **not** a WSL2-hosted app
> stack (WSL2 is only Docker Desktop's backend for the containers), and there is **no** native
> PostgreSQL, Redis or Celery in Tier B — those stay in the Linux containers. Cloud BYOK and
> local-first defaults are unchanged from the Linux path.

## Prerequisites

- **Windows 10/11 x64.**
- **Docker Desktop** with the **WSL2 backend** (for the containers only — the llama server runs
  natively on Windows, not inside WSL2 or Docker).
- **Git Bash or PowerShell.** Git Bash is needed for `scripts/lib/ensure_env.sh` and other `*.sh`
  scripts; `Makefile` targets are POSIX (use `docker compose -f deploy/docker-compose.yml …`
  directly from PowerShell if you do not have `make`).
- **NVIDIA driver** for the CUDA build you use: CUDA 12.4 llama.cpp builds need driver **≥551.61**;
  the Linux default in `scripts/setup_models.sh` is the **13.5** variant (`LLAMA_CUDA_VARIANT`
  default `13.5`, script comment: driver 620+ / CUDA UMD 13.5; older drivers → `12.8`). Pick the
  variant that matches your driver.
- Repo cloned, e.g. `git clone https://github.com/ibraramin/ledgerlens.git`.

## Steps

### 1. Create `deploy/.env` with generated secrets

Compose **requires** `LL_JWT_SECRET` and `LL_ADMIN_PASSWORD` (blank in `deploy/.env.example`; compose
stops with `?` errors if they are missing), and `POSTGRES_PASSWORD` (example value
`ledgerlens`, the documented local-dev value). Either:

- **Git Bash (recommended):**
  ```bash
  bash scripts/lib/ensure_env.sh
  ```
  This copies `deploy/.env.example` → `deploy/.env` if absent and generates `LL_JWT_SECRET`,
  `LL_ADMIN_PASSWORD`, `LL_ADMIN_EMAIL` (default `admin@ledgerlens.local`) and
  `LL_SETTINGS_ENC_KEY`. (The script uses `sed`, optional `openssl` with a Python fallback, and
  `chmod 600 || true` — POSIX tools, so Git Bash or WSL bash is required.)
- **Manually:** copy `deploy/.env.example` → `deploy/.env` and fill `LL_JWT_SECRET` (32+ hex) and
  `LL_ADMIN_PASSWORD` yourself. Never commit `deploy/.env`.

### 2. Native llama.cpp (host-side model + server)

Candidate PowerShell scripts (Plan 09 **B2**, mirroring the Linux scripts; **runtime verification
pending**, see the note below):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_models.ps1   # models + llama.cpp (mirrors setup_models.sh)
powershell -ExecutionPolicy Bypass -File scripts\start_llm.ps1      # start llama-server on 127.0.0.1:8081
powershell -ExecutionPolicy Bypass -File scripts\start_llm.ps1 -Stop  # stop (Linux: start_llm.sh --stop)
```

What the **bash** scripts do today (the source of truth these ports mirror — `/home` Linux path,
read 2026-12-26):

- `scripts/setup_models.sh`: downloads llama.cpp prebuilt CUDA binaries pinned to `LLAMA_TAG`
  (default `b13604`) + the matching `cudart` archive, sha256-verifies them for the default tag /
  variant, extracts into `~/models/ledgerlens/llama.cpp`, and records the server path in
  `.server_path`. Downloads **`Qwen3-4B-Instruct-2507-Q4_K_M.gguf`** (sha256-verified) into
  `models/ledgerlens/gguf/`. With `--all` it also fetches fastembed embed/rerank models via
  `uv` (`--llm-only`/`--skip-embeddings` skips them). `LL_MODELS_DIR` overrides the models dir.
  On Linux the archives are `*-bin-ubuntu-cuda-<variant>-x64.tar.gz`; `scripts/setup_models.ps1`
  (B2, landed 2026-12-26) mirrors this with `llama-b13604-bin-win-cuda-13.5-x64.zip` +
  `cudart-llama-b13604-bin-win-cuda-13.5-x64.zip` (variant via `LLAMA_CUDA_VARIANT`, default `13.5`),
  sha256-verifying the GGUF only — the `.sh` pins no Windows zip hashes, so the `.ps1` does not
  invent any. Runtime on Windows is still unverified.
- `scripts/start_llm.sh`: launches `llama-server` on `127.0.0.1:8081` with
  `-m <gguf> --host 127.0.0.1 --port 8081 -ngl 99 -c 4096 -fa on --jinja -np 1 --no-webui`
  (`LL_LLM_HOST`, `LL_LLM_PORT`, `LL_LLM_NGL`, `LL_LLM_CTX`, `LL_GGUF_PATH` override). It is
  idempotent (skips start if `/health` answers `ok`), waits up to 120 s for `/health`, and writes
  its PID/log to `/var/tmp/opencode/ledgerlens-llama-server.{pid,log}` on Linux. The Windows port
  replaces `setsid`/`LD_LIBRARY_PATH`/`kill -0` with `Start-Process`, the `cudart-*` dir prepended
  to the child `PATH`, and `%TEMP%\ledgerlens-llm.{pid,out.log,err.log}` (env-overridable). It also
  supports `-Stop` and `-Status`. Runtime on Windows is still unverified.
- Note: on Linux the CUDA runtime ships in a sibling `cudart-*` directory added to
  `LD_LIBRARY_PATH`; on Windows the DLLs must be found next to `llama-server.exe` or on `PATH`.

> `scripts/setup_models.ps1` / `scripts/start_llm.ps1` landed with B2 (2026-12-26) but have not
> been executed on Windows yet — treat the first run as a smoke test and capture the evidence below.

### 3. Start the compose stack

From the repo root (PowerShell, cmd, or Git Bash), with `deploy/.env` in place and Docker Desktop
running:

```powershell
docker compose -f deploy/docker-compose.yml up -d --build
```

Services and host ports in `deploy/docker-compose.yml` today (all bound to `127.0.0.1`):

| Service | Image / build | Host port | Notes |
|---|---|---|---|
| `db` | `paradedb/paradedb:0.28.3-pg19` | `127.0.0.1:5433` → 5432 | `POSTGRES_PASSWORD` required; volume `pgdata` |
| `redis` | `redis:7-alpine` | `127.0.0.1:6380` → 6379 | — |
| `api` | `deploy/Dockerfile.api` | `127.0.0.1:8000` → 8000 | runs `alembic upgrade head && uvicorn …`; health `/health` |
| `worker` | `deploy/Dockerfile.api` | — | Celery `-Q doc --concurrency=2` |
| `worker-llm` | `deploy/Dockerfile.api` | — | Celery `-Q llm --concurrency=1` |
| `worker-beat` | `deploy/Dockerfile.api` | — | Celery beat |
| `web` | `deploy/Dockerfile.web` (nginx) | `127.0.0.1:8088` → 80 | serves the SPA |

The compose file already points the backend at the host LLM:
`LL_LLM_BASE_URL: ${LL_LLM_BASE_URL:-http://host.docker.internal:8081/v1}`,
`LL_LLM_MODEL: ${LL_LLM_MODEL:-qwen3-4b-instruct-2507}`, `LL_EXTRACTION_MODE: ${LL_EXTRACTION_MODE:-auto}`,
and declares `extra_hosts: "host.docker.internal:host-gateway"` on `api`, `worker` and `worker-llm`
(the services that call the LLM). Docker Desktop on Windows normally resolves
`host.docker.internal` to the host loopback — **unverified** here. `worker-beat` and `web` do not
declare `extra_hosts` (they do not call the LLM).

### 4. Open the web UI

- Web UI: **http://localhost:8088**
- API Swagger: **http://localhost:8000/docs** (auth-gated when auth is on; `/health` and `/ready` are
  public)
- Admin login: read `LL_ADMIN_EMAIL` / `LL_ADMIN_PASSWORD` from `deploy/.env`
  (`grep '^LL_ADMIN_' deploy/.env` in Git Bash, or open the file).

**Stop / logs:** `docker compose -f deploy/docker-compose.yml down`, and
`docker compose -f deploy/docker-compose.yml logs -f <service>`.

## Verification checklist (B3/B6) — **NOT YET RUN on Windows**

Nothing below has been executed on Windows. A Wine/Bottles attempt on 2026-12-26 was blocked before
PowerShell could start (see the status note above) and does not change this. A founder on a Windows
host should run these and record the output.

```powershell
# From repo root, PowerShell
powershell -ExecutionPolicy Bypass -File scripts\setup_models.ps1
powershell -ExecutionPolicy Bypass -File scripts\start_llm.ps1
curl.exe -s http://127.0.0.1:8081/health          # expect: ok
docker compose -f deploy/docker-compose.yml ps    # expect 7 services running / healthy where checked
docker compose -f deploy/docker-compose.yml logs --tail=50 api worker worker-llm
curl.exe -s http://127.0.0.1:8000/health
curl.exe -s http://127.0.0.1:8000/ready
curl.exe -sI http://127.0.0.1:8088/               # web UI reachable
Get-Content "$env:TEMP\ledgerlens-llm.err.log" -Tail 50   # stderr log written by start_llm.ps1
```

Smoke test (UI): log in at http://localhost:8088 with the admin credentials from `deploy/.env`,
upload an invoice (PDF or image) and confirm it reaches `completed`; if the local llama server is
running and extraction mode is `auto`, the llama log should show a request. Uploading with the llama
server stopped should still complete on the deterministic tier with a fallback warning (README).

**Evidence to capture and send back** so B6 can close:

1. Full `docker compose -f deploy/docker-compose.yml ps` output (image, status, ports).
2. `docker compose … logs --tail=100 api` and `--tail=100 worker-llm` (startup + one processed doc).
3. Tail of the llama-server log (`%TEMP%`, path printed by `start_llm.ps1`) including the CUDA
   device / offload lines.
4. Output of `curl.exe http://127.0.0.1:8081/health`, `/health` and `/ready`.
5. The smoke-test result (document id/status and whether the LLM was invoked).
6. Windows version, `nvidia-smi` output, Docker Desktop version, and the variant you used
   (CUDA 12.4 / 13.5).

## Troubleshooting

- **Docker Desktop not running / engine not reachable:** start Docker Desktop and wait for the
  whale to go green; `docker info` should succeed. `docker compose … up` fails with a pipe/named-pipe
  error until the engine is up.
- **`host.docker.internal` unreachable from a container:** `api`, `worker` and `worker-llm` already
  declare `extra_hosts: host.docker.internal:host-gateway`, so no compose edit is needed. Check first
  that the host answers `curl.exe http://127.0.0.1:8081/health`. If the container still cannot reach
  it, test from inside the container
  (`docker compose -f deploy/docker-compose.yml exec api python -c "import urllib.request;print(urllib.request.urlopen('http://host.docker.internal:8081/v1/models',timeout=3).status)"`),
  check Docker Desktop's host-networking/WSL2 settings, and check Windows Firewall (next item).
  Linux has a similar documented bridge→host loopback caveat (README: `scripts/eval.sh` shows the
  host-networking pattern); Windows behaviour here is **unverified**.
- **`cudart` DLL missing / `llama-server.exe` fails to start with a DLL error:** extract the matching
  `cudart-llama-<tag>-bin-win-cuda-<variant>-x64.zip` from the same llama.cpp release and put its
  DLL directory on `PATH` (or next to `llama-server.exe`); make sure the variant (12.4 / 13.5)
  matches your NVIDIA driver. The `.ps1` is expected to handle the DLL path automatically (B2).
- **Port already in use:** Tier B host ports are **5433** (Postgres), **6380** (Redis), **8000**
  (api), **8088** (web) from `deploy/docker-compose.yml`, and **8081** (llama-server). Find the
  listener with `netstat -ano | findstr ":8081"` / `Get-NetTCPConnection -LocalPort 8081` and stop
  or reconfigure the other process. `LL_LLM_PORT` (sh) changes the llama port, but compose's
  `LL_LLM_BASE_URL` default must be updated in `deploy/.env` to match.
- **4 GB VRAM / slow or OOM on a 4 GB GPU:** `start_llm.sh` defaults to `-ngl 99` (all layers
  offloaded), `-c 4096`, `-fa on`, `-np 1`. Lower `LL_LLM_NGL` (e.g. 20–30) or `LL_LLM_CTX` to
  offload fewer layers / use a smaller context if `llama-server` runs out of VRAM. 4 GB fit with
  the Windows CUDA build is **unverified** (ADR-0007).
- **Windows Firewall prompt for `llama-server.exe`:** the server binds `127.0.0.1:8081` only, so
  loopback access is enough; if a prompt appears, allow it on Private networks only (or cancel — do
  not expose it on Public). Docker Desktop→host traffic via `host.docker.internal` is the path to
  test if the backend cannot reach the LLM.
- **Web build scripts on Windows:** `apps/web/package.json`'s `build:demo` / `preview:demo` now use
  `cross-env` and `clean` uses `rimraf` (Plan 09 B4 converted them from the POSIX env prefix /
  `rm -rf`), so they run in PowerShell, cmd and Git Bash alike — still **unverified** on a real
  Windows host.
- **`make` / other `scripts/*.sh`:** these are bash/POSIX and target Linux; several default to
  `/var/tmp/opencode` temp paths. Prefer the direct `docker compose` commands above on Windows.
  Tier B does not claim the bash verification scripts (`api_checks.sh`, `e2e.sh`, `eval.sh`, …)
  work on Windows.
