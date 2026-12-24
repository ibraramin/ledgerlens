# Session handoff — 2026-12-25 (cloud BYOK wiring: DONE @ `457f531`/`81db375`/`d991522`)

## Objective (this session)
Wire cloud LLM options so users can bring their own API keys (local Qwen stays the measured-best
default), approved as options 1+2+3: (1) env BYOK template/docs/test, (2) Settings UI display of
LLM style/host, (3) full in-app key entry per approved sub-plan (encrypted DB row, admin-only).
Windows Tier C was founder-chosen earlier but explicitly deferred behind this ("before windows")
— no Windows changes in this burst.

## Phase / plan
- Phase: **P8-complete** (post-release follow-up on `main`) · Plan: none (founder-directed burst;
  UI research record `docs/evidence/byok-ui/RESEARCH.md`)
- Repo `/home/shafin/projects/ledgerlens`, branch `main`: started clean @ `a7f0fd3`; code commits
  `457f531` (backend), `81db375` (web), `d991522` (docs/test) + this state close commit. Tag
  `v1.0.0` untouched (`a60b49e` → `8ecba20`).

## Decisions made (append-only; full list in `state/session-state.json`)
- Founder clarified "1+2+3" as options 1+2+3 (env + UI display + UI key entry), then approved the
  UI sub-plan as recommended: encrypted singleton DB row, admin-only, full form fields, test probe.
- Storage: `llm_provider_settings` singleton (migration `c8f1a2b3d4e5`, down `b3c4d5e6f7a8`); key
  AES-GCM at rest (fresh 12-byte nonce/encrypt), master key `LL_SETTINGS_ENC_KEY` (b64url/hex
  32-byte; `ensure_env.sh` generates `token_urlsafe(32)`, chmod 600 on generation). Unset/invalid
  enc key → PUT of a key returns 503; env config remains fallback everywhere.
- Resolution: `resolve_llm_config()` (new `ai/llm_config.py`) consulted by `build_provider` and
  `llm_tasks.llm_complete`; `extraction_mode="never"` gate restored inside `llm_complete` (R1 major:
  refactor had routed the task through ungated `build_provider_from_config`); admin test probe
  intentionally ungated. Key never transits Celery args/Redis; both workers read DB at build time.
- Endpoints (`/api/v1/admin/llm-provider`, `require_admin`): GET effective masked display (decrypt
  failure mirrors env fallback, matching `/system/info`), PUT (blank key = keep, `clear_api_key`
  mutex, caps api_key ≤2048 / extra_headers ≤32 keys, URL userinfo rejected), DELETE, POST test
  (class-only errors). Out schema has no key/ciphertext field; hint = last4 only.
- Web: `LlmProviderCard` (admin + auth-enabled + non-demo only; password never refilled, cleared on
  save; clear-key also applies to Test probe via `api_key:""`), System & models rows now include
  LLM API style + endpoint host from `SystemInfo.llm`; demo stubs env-shaped no-ops.
- Env path: `.env.example` LLM block (`LL_LLM_*` ×6, `LL_SETTINGS_ENC_KEY`) + OCR-VLM lines;
  README two-path BYOK guide with honest v1.1 caveat (cloud incomplete vs local Qwen 126 hybrid);
  guard test pins template vars. Compose already passed `LL_LLM_*` via `&backend_env` — unchanged.
- Ops notes: first full-suite run caught the never-gate regression + stale `openapi.json` (regs
  after schema caps) — both fixed, OpenAPI regenerated. Migration evidence initially missing as a
  saved artifact (orchestrator scratch-DB attempts failed on a missing `-f` compose flag, not the
  migration); clean cycle then saved to `gate-migration.log`.

## Risks / open questions
- Rotating/losing `LL_SETTINGS_ENC_KEY` makes the saved key undecryptable → env fallback; admin
  must re-enter. Documented in README/state.
- `extra_headers` values stored plaintext in the settings row (admin-entered; may hold credential
  headers) — this server only, admin-set.
- Global validation handler may echo the submitter's own oversized input (pre-existing `main.py`
  pattern, `no-store`; R2 nit — strip `input`/`ctx` if touched). `ensure_env` chmod 600 only on the
  enc-key generation branch (pre-existing for JWT/admin writes).
- Admin-set `base_url` is a trusted SSRF surface by design (admin-only; internal/cloud LLM targets
  intended). Single workspace-shared key: every user's extraction uses the admin-set endpoint
  (documents' text goes there when configured — disclosed in README/AI_DISCLOSURE).
- Cloud measured passes remain incomplete (v1.1: DeepSeek 33, Muse 2 hybrid invocations);
  no comparative claim made. Root causes unresolved (logs torn down).

## Blockers
- None. Panel: R1 APPROVE (rerun), R2 APPROVE (rerun), Q1 APPROVED (final rerun), Q2 APPROVED
  (rerun), R3 fresh APPROVE — zero blockers. Screenshot gate PASS (vision).

## Next actions (ordered, first action explicit)
1. Orchestrator: verify post-push CI on `main` + `bash scripts/delivery_check.sh --live`, record
   in final report (no code changes regardless of outcome).
2. **Windows Tier C** (founder-chosen, deferred): separate burst, re-plan at its approval gate —
   fully-native Windows (PowerShell entry points, Windows llama.cpp, Celery/DB/Redis story);
   cannot be runtime-verified from this Linux host.
3. Optional nits only otherwise (validation-handler input echo; smoke trap timing;
   `ocr_vlm_prompt_version` bump on OCR-VLM host change).

## Uncommitted files
- Docs/state close commit on `main` (on top of `d991522`): `state/session-state.json`,
  `state/handoff/latest.md`, `docs/activeContext.md`, `CHANGELOG.md`; no code/test edits.
- Gate logs + screenshots stay local-only: `/var/tmp/opencode/byok/gate-*.log`,
  `/var/tmp/opencode/shots/byok/settings-{llm-card,full}.png`. `deploy/.env` (gitignored) gained
  `LL_SETTINGS_ENC_KEY` locally via `ensure_env.sh` — never committed.

## Verification table (claim → evidence)
| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| Full API suite | `uv run pytest -q` @ final tree → `/var/tmp/opencode/byok/gate-full-pytest-final.log:3` | **389 passed** (first run 386+1 fail on queue-never regression + stale OpenAPI; both fixed, rerun clean) |
| Web suite + typecheck | `gate-web-vitest2.log` / `gate-web-typecheck.log` | **338 passed (27 files)**; `tsc --noEmit` exit 0 |
| Ruff / mypy | `gate-ruff2.log:1` / `gate-mypy2.log:1` | `All checks passed!` / `Success: no issues found in 70 source files` |
| Eval drift guard | `gate-drift2.log:2` | `EVAL CHECK OK` (rendered block + `eval-latest.json` untouched) |
| Delivery checks (local) | `gate-delivery2.log:2` (+ rerun post-README-fix) | `DELIVERY CHECK OK (84 checks passed)` |
| Migration up/down/up | `/var/tmp/opencode/byok/gate-migration.log` (scratch DB on compose postgres) | empty → `c8f1a2b3d4e5 (head)` → downgrade `b3c4d5e6f7a8` → re-upgrade; `current`/`heads` head; 0 tracebacks; full stack also booted healthy (api applies head on startup) |
| Never-mode gate restored | `tests/test_llm_provider_settings.py:514` (never + base_url → `llm_disabled`, builder not called) + R1 rerun parity check vs `llm.py:488` | pass, in 389 |
| Encrypted storage + masking | `test_llm_provider_settings.py` (crypto roundtrip/wrong-key, PUT stored≠plaintext, GET hint-only, 403 non-admin, 422s, 503 w/o enc key, clear/keep/Delete) | pass, in 389 |
| Screenshot gate (UI change) | `/var/tmp/opencode/shots/byok/settings-llm-card.png` + `settings-full.png`, @vision inspected | **PASS** — card rendered populated (env source, `qwen3-4b-instruct-2507`, `host.docker.internal`, key "Not set", Save/Test/Clear legible), no errors/defects |
| Research-first gate | `docs/evidence/byok-ui/RESEARCH.md` (committed in `81db375`) | 3 viewer types, card format/readback/density recorded before implementation |
| Panel — R1 correctness | lane + rerun (never-gate major → fix → APPROVE) | **APPROVE** (rerun) |
| Panel — R2 contract/security | lane + rerun (GET display, redaction, caps, chmod verified) | **APPROVE** (rerun) |
| Panel — Q1 verbatim scope | lane + 2 reruns (README two-paths + secrets-bullet fixes) | **APPROVED** (final rerun) |
| Panel — Q2 acceptance/evidence | lane + rerun (migration artifact closed the sole gap) | **APPROVED** (rerun) |
| Panel — R3 fresh confirmation | fresh lane | **APPROVE** |
| JSON state valid | `python3 -c json.load(state/session-state.json)` | OK — 77 decisions / 26 risks / 17 next / 54 artifacts, phase `P8-complete`, audit counter 9 |
| Post-push CI + live delivery | pending at commit time — verified post-push by orchestrator (`gh run watch`, `delivery_check --live`, `git ls-remote`) | pending at commit time — verified post-push by orchestrator |

## Screenshots / artifacts
- Screenshots (local-only): `/var/tmp/opencode/shots/byok/settings-llm-card.png`,
  `settings-full.png` (vision PASS recorded above).
- Gate logs (local-only): `/var/tmp/opencode/byok/gate-*.log` (full suites, migration, web).
- Code commits: `457f531` (backend, 18 files), `81db375` (web, 12 files), `d991522` (docs/test).

## Next session signposts
- Branch/tip: `main` @ `d991522` + this close-out commit; pushed to `origin/main`; tag `v1.0.0`
  untouched at `8ecba20`.
- State: `state/session-state.json` (appended; audit counter 9) · Handoff:
  `state/handoff/latest.md` · Context: `docs/activeContext.md` · `CHANGELOG.md` `[Unreleased]`.
- Evidence: `/var/tmp/opencode/byok/gate-*.log` (389 passed) ·
  `/var/tmp/opencode/shots/byok/` · `docs/evidence/byok-ui/RESEARCH.md`.
- First action: orchestrator records post-push CI + `delivery_check --live` in the final report;
  then (founder-directed) Windows Tier C planning in a fresh burst.
- Holds: never commit `deploy/.env`/keys/datasets/models; no force-push; no tag operations;
  rendered EVALUATION block + `eval-latest.json` untouched; local-first defaults unchanged
  (cloud only when operator configures env or admin saves in-app settings).
