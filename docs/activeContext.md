# Active Context (rolling memory)

## Current task
**Interview submission polish DONE, committed + pushed (2026-12-26; Windows support parked by founder — B3/B6
deferred until further notice, Wine BLOCKED record stands). Done: currency false-error fix (full
ISO 4217 in `normalize.py`; tabular validates, free-text scans case-sensitive vs English-word
collisions), frontend needs-review clarity (Extraction-completed banner + validation-check copy,
research-first record `docs/evidence/submission-polish/RESEARCH.md`, screenshot gate PASS),
Kokoro-82M walkthrough re-assembled (no re-record; MP4 committed at `docs/assets/walkthrough.mp4`,
README poster blob-linked per founder edit+push direction), README dashboard hero removed. Gates:
api_checks 392 passed, web_checks OK, delivery 84 OK. Phase stays P8-complete; tag v1.0.0
untouched; ADR-0007 proposed; polished main pushed to origin.** Prior: Windows Tier B B1+B2+B4 DONE and merged
locally to `main` @ `1b832a4` (NOT pushed). A 2026-12-26 Wine/Bottles attempt to
run pwsh 7.7.1 was BLOCKED before PowerShell could start (`.NET 11` `System.Runtime.dll` load
failure under Wine 11.23; hang under Bottles 67.12) — no `.ps1` parsed/executed, recorded in
`docs/WINDOWS.md` + CHANGELOG; founder chose accept-BLOCKED. Tier B remains UNVERIFIED pending a
real Windows host.** Founder
approved "Approve B1+B2+B4" (B3/B5/B6 deferred to a founder Windows host). Commits: `675c32b`
(`scripts/setup_models.ps1` + `scripts/start_llm.ps1` mirroring the `.sh` originals incl. GGUF
sha256, no invented Windows-zip hashes; `apps/web` cross-env/rimraf + lockfile) and `e4bb456`
(`docs/WINDOWS.md` unverified-labelled, README link, `.env.example` comments, `docs/TESTING.md`
CI note, `CHANGELOG.md` bullet) on top of clean `main` @ `1eeaeff`. Panel: R1 APPROVE, R2
APPROVED, Q1 APPROVED, Q2 CHANGES_REQUESTED (evidence gaps) → fix batch (stale WINDOWS line,
no-pwsh note, ps1 `-Stop` pidfile + `LL_LLM_LOG` fallback minors) → Q2 rerun APPROVED, R1 rerun
APPROVE, R3 fresh confirmation APPROVE (non-blocking: pin Windows llama.cpp/cudart zip sha256
before B6); zero unresolved blocking findings. Gates: `bash scripts/web_checks.sh` exit 0 (WEB
CHECKS OK) + `bash scripts/delivery_check.sh --local` 84 OK; logs
`/var/tmp/opencode/tierb/web_checks.log` and `/var/tmp/opencode/tierb/clean-rebuild.log`
(CLEAN-OK→REBUILD-OK). PowerShell AST parse NOT run (no `pwsh` on the Linux host — disclosed in
ps1 headers + `docs/WINDOWS.md`). No bash/compose/apps-api/NORTH-STAR/CI changes.

## Closed previous stage — Windows Tier C Phase 0 DONE; founder chose Tier B (2026-12-25, docs-only commit `b937b3b` on main)
Founder approved **Phase 0 only** (research/spec, no code; verification path = `windows-latest`
CI). Delivered `docs/plans/09-windows-tierc.md` +
`docs/adr/0007-windows-tierc-native-support.md` (proposed) + one CHANGELOG bullet. Verdict
**NO-GO for Tier C strict**: `pg_search` has no native Windows build (upstream issue #2686 open;
Plan 09 L27) and Celery prefork/signal time limits are unsupported on Windows (Plan 09 L30; solo
fallback, threads pool unverified). **Founder chose Tier B 2026-12-25** at Plan 09's approval gate
(L66-102; Tier C-lite/stop rejected). No code/CI/NORTH-STAR changes; no Windows
runtime used (inspection-only). Panel R1/R2/Q1/Q2/R3 all APPROVE (R3 after 4 minor wording
fixes), zero blockers. DoD: `bash scripts/delivery_check.sh --local` → DELIVERY CHECK OK (84
checks), exit 0. Risks: `windows-latest` Docker runs Windows containers only (Tier B compose
verification likely needs a founder Windows host); threads-pool/beat unverified; Windows extends
beyond the founder-owned NORTH-STAR Linux/RTX 3050 hard constraint.

## Closed previous stage — Cloud BYOK DONE (2026-12-25, main `457f531`+`81db375`+`d991522` + docs/state close)
Two ways to supply a cloud LLM key, local Qwen default unchanged:
(1) env — `LL_LLM_*` now templated in `deploy/.env.example` + README guide + guard test;
(2) in-app — admins enter endpoint/model/style/key in **Settings → LLM provider**, stored
AES-GCM-encrypted (`llm_provider_settings`, migration `c8f1a2b3d4e5`, master key
`LL_SETTINGS_ENC_KEY` via `ensure_env.sh`), masked readback only, test-connection probe,
clear-to-revert; `resolve_llm_config()` overrides env in both workers (`never`-mode gate
restored in `llm_complete`), `/system/info` shows effective model/style/host. Gates: API
389 passed, web 338 passed, ruff/mypy clean, drift OK, delivery 84 OK, scratch migration
cycle clean, screenshot vision PASS (logs `/var/tmp/opencode/byok/`, shots
`/var/tmp/opencode/shots/byok/`). Panel R1/R2/Q1/Q2/R3 all APPROVE after reruns, zero
blockers. Tag `v1.0.0` untouched. Queued next (founder-chosen Tier C, deferred): fully-native
Windows support as a separate burst. Residuals: enc-key rotation requires re-entering the
saved key; `extra_headers` values plaintext at rest (admin-entered); validation handler may
echo submitter's own input (pre-existing).

## Closed previous stage — v1.1 panel blocker fixes DONE (2026-12-24, code commit `9990c85`)

## Previous stage — v1.1 docs stage DONE (2026-12-24, code tip `85b06df`)
Documented generic OpenAI-compatible LLM provider (`70329de`), selectable OCR engines `rapidocr`
default | `glm_ocr` | `paddleocr_vl` with per-page fallback (`cc1e156`, ADR-0006), HTML-table fix
(`d66ea47`), strict Responses schema (`85b06df`), vision probe (`def371d`) and the verified
ablation: specialist OCR 145 docs — RapidOCR stays default (SROIE 0.2025/0.2152, synthetic 0.9972,
table 44/45); GLM post-fix table 22/45 (0/45 before); Paddle 2/45. Cloud text LLM on the 180-doc
sample are **incomplete passes** (DeepSeek 0.7063/0.7968/table 60/90 with 33 hybrid invocations;
Muse v2 0.6793/0.7763/table 59/90 with 2; local Qwen P7 baseline 0.797/0.859/71.1% with 126);
vision probes DeepSeek 2/30, Muse v2 0/30 (`empty_content`; pre-fix 30× HTTP 400). Cloud iteration
stopped; root cause unresolved (worker logs torn down). Updated: `docs/EVALUATION.md` v1.1
section (outside rendered block), README, PIPELINES, AI_DISCLOSURE, ADR-0006,
`docs/evidence/v11/RUNBOOK.md` (executed), CHANGELOG, state, handoff. Raw artifacts local-only
under `/var/tmp/opencode/v11/` (not committed).

## Previous milestone: P8 delivery COMPLETE (2026-12-24)
Public repo https://github.com/ibraramin/ledgerlens · Pages https://ibraramin.github.io/ledgerlens/ ·
release/tag `v1.0.0` at `8ecba20` (walkthrough MP4, 7,011,618 B, sha256 `ef19ea0a…`). Final local
gate **PASS 6/6** at `8ecba20` (`/var/tmp/opencode/gates/gate-20261224-111443.log`): 315 backend
tests, 326 web tests, Playwright live 10 + demo 1, delivery_check `--local` 89 checks, eval +
benchmark drift. CI green `51517056930` @`2193262`; Pages `51513736048` @`21ea4ac`;
`delivery_check --live` PASS 102 checks; all panel lanes APPROVE. Submission delivered.

## Project
- Repo: `/home/shafin/projects/ledgerlens` · branch `main` · remote `origin`
  (`https://github.com/ibraramin/ledgerlens.git`, public) · deadline **2026-12-27**
- North star: `docs/NORTH-STAR.md` (confirmed; Plans 1–8 complete) · Spec:
  `docs/specs/001-ledgerlens.md` · Plans `00`–`08` (all DONE) + `09` Phase 0 DONE (docs-only,
  `b937b3b`) · ADRs `0001`–`0006` + `0007` (proposed)
- Docs: `README.md`, `docs/{ARCHITECTURE,SCHEMA,PIPELINES,PROMPTS,AI_DISCLOSURE,WALKTHROUGH,
  DELIVERABLES,EVALUATION,BENCHMARKS,TESTING,SECURITY}.md`; diagrams in `docs/assets/`
- Evidence: `docs/evidence/p8/{VERIFICATION,SCREENSHOT-REVIEW}.md`; `docs/evidence/p1..p7/`
- Release: https://github.com/ibraramin/ledgerlens/releases/tag/v1.0.0

## P8 delivery at a glance
- **Docs/diagrams:** README rewrite; architecture + pipeline + ER diagrams; data dictionary +
  index rationale; pipelines, prompts, AI disclosure, walkthrough, deliverables docs; MIT
  `LICENSE`; committed screenshots + walkthrough poster; observer PASS (local + deployed).
- **CI/Pages:** `.github/workflows/ci.yml` (ParadeDB PG19 + Redis services, ruff/mypy/pytest,
  eval/bench drift, delivery check; web typecheck/Vitest/builds) + `pages.yml` (static
  `VITE_DEMO=true` → GitHub Pages). `PW_DEPLOYED_URL` + `./`-relative demo navigations for the
  `/ledgerlens/` subpath.
- **Walkthrough:** 9 chapters, 3:46, 1440×900 H.264/AAC + TTS narration, recorded on the real
  compose stack (`scripts/walkthrough.sh`, `scripts/walkthrough_video.py`,
  `apps/web/scripts/walkthrough.mjs`); release asset `walkthrough.mp4`.
- **CI-caught fixes:** `.gitignore` `data/` had excluded `apps/web/src/data/*` → `/data/`
  root-only + 4 files + ignored-source guard; two probe tests moved to `tmp_path`; evidence/CHANGELOG
  committed. Full history in `docs/evidence/p8/VERIFICATION.md`.
- **Panel fixes (`8ecba20`):** README env templates; AI disclosure compose-profile claim;
  PIPELINES backoff; ARCHITECTURE repo map; delivery_check hardening (`.env.*`, missing-run fail,
  tag ancestry, no MP4 body read); walkthrough partial-start teardown. Release/tag re-cut at
  `8ecba20` (asset unchanged). Close commit (docs/state only) records final CI, verdicts and
  updates state/handoff/context/NORTH-STAR stage/README repo map/CHANGELOG.

## In progress
- Submission polish (currency fix + frontend copy + Kokoro walkthrough + README hero removal)
  implemented, gates green, screenshot PASS; panel R1/R2/Q1/Q2 APPROVED + fresh confirmations
  APPROVED; committed (`84d0205`+`8fc516c`+blob close-out) and pushed. Windows Tier B
  parked by founder (B3/B5/B6 deferred, no host work until revived).

## Next (in order)
1. Done: founder-directed README edit + push — Kokoro MP4 committed at
   `docs/assets/walkthrough.mp4`, README poster links the blob player; pushed to origin.
   Optional later: swap for a user-attachment bare URL via browser upload.
2. (Parked) **B3/B6 host verification checklist in `docs/WINDOWS.md`** on a founder Windows
   host with Docker Desktop (windows-latest Docker runs Windows containers only; pin Windows
   llama.cpp/cudart zip sha256 before B6; PowerShell AST parse/scripts never executed on the
   Linux host). B3/B5/B6 deferred per Plan 09 L104-123; ADR-0007 stays proposed until Tier B
   verification passes.
2. Optional follow-ups only (all non-blocking): strip `input`/`ctx` echo in the global validation
   handler (R2 nit, pre-existing); move `smoke_extract.sh` EXIT trap before the override write;
   bump `ocr_vlm_prompt_version` when the OCR-VLM endpoint host changes (remote cache identity
   excludes endpoint host); re-enter saved cloud key after `LL_SETTINGS_ENC_KEY` rotation.
3. If cloud/vision iteration resumes (option C, not taken): retain worker logs before stack
   teardown, diagnose the DeepSeek `DecodingError` / empty-content vision failures, repeat
   runs before comparative claims.
3. From v1.0.0 (non-blocking): pin Actions by commit SHA, clean supporting screenshots,
   human-narrated walkthrough, branch protection on `main`. Hosted backend stays out of scope
   (ADR-0004).

## Blockers / holds
- None. v1.1 merged fast-forward to `main` (`d294ff0..20cc825`), pushed, all panel lanes APPROVE.
- v1.1 residuals: cloud passes incomplete (33 / 2 hybrid invocations; root cause unresolved),
  vision probes empty (28/30 and 30/30), Ollama GLM ~291 s/page note unverified (no log), single
  seed-42 runs; raw artifacts local-only cannot be re-audited outside this host.
- Holds: never commit datasets/secrets/models (`eval/data`, `deploy/.env`, models gitignored);
  static Pages demo only; no force-push; compose stack down; llama-server stopped.
- P8 residuals (non-blocking): mutable major action tags + Node 20 deprecation warnings; live
  checks status-level (tag ancestry + latest CI on HEAD + latest Pages success; Pages run is
  @`21ea4ac`); no branch protection/custom domain; walkthrough has transient loading/filter
  frames (observer PASS); supporting screenshot polish notes; synthesized narration; P7 and
  earlier residuals remain in `state/session-state.json`.
