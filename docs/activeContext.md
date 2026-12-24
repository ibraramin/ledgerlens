# Active Context (rolling memory)

## Current task
**Cloud BYOK DONE (2026-12-25, main `457f531`+`81db375`+`d991522` + docs/state close; phase
stays P8-complete).** Two ways to supply a cloud LLM key, local Qwen default unchanged:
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
  `docs/specs/001-ledgerlens.md` · Plans `00`–`08` (all DONE) · ADRs `0001`–`0006`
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
- Nothing in progress. Cloud BYOK committed on `main` (`457f531`+`81db375`+`d991522` +
  docs/state close); panel all APPROVE, zero blockers. Windows Tier C queued (deferred).

## Next (in order)
1. **Windows Tier C (founder-chosen, deferred behind BYOK):** fully-native Windows support as a
   separate burst — re-plan at that gate (PowerShell entry points, Windows llama.cpp host path,
   Celery solo-pool + Postgres/Redis story; cannot be runtime-verified from this Linux host, so
   claims must stay inspection-labeled). Orchestrator records post-push CI +
   `delivery_check --live` for BYOK in the final report.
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
