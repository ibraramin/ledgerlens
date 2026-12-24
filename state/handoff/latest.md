# Session handoff — 2026-12-24 (v1.1: merged to main at `20cc825`; close-out)

## Objective (this session)
Close out v1.1: merge branch `feat/v1.1-provider-vision` into `main` via fast-forward merge
(`d294ff0..20cc825`), record the parallel panel verdicts (all APPROVE, zero blockers) in one
docs/state-only close commit, push `main` (post-v1.0.0; tag `v1.0.0` untouched), then verify
post-push CI + `scripts/delivery_check.sh --live`. No code edits, no tag operations, no force push,
no benchmark/cloud calls, no secrets printed.

## Phase / plan
- Phase: **P8-complete** (v1.1 is post-release work on branch `feat/v1.1-provider-vision`; not a
  phase change) · Plan: none (branch work; runbook `docs/evidence/v11/RUNBOOK.md`)
- Repo `/home/shafin/projects/ledgerlens`, branch `main` @ fast-forward merge commit `20cc825`
  (`d294ff0..20cc825`; feature branch `feat/v1.1-provider-vision` tip) + this close-out commit;
  pushed to `origin/main` (post-v1.0.0). Tag `v1.0.0` remains untouched at `8ecba20`.
  Deadline 2026-12-27.
- Code commits on branch: `70329de` (generic provider config), `cc1e156` (selectable OCR engines +
  fallback), `e37c761` (eval prep + runbook), `def371d` (cloud vision probe), `d66ea47`
  (HTML-table fix), `85b06df` (strict Responses schema), **`9990c85` (panel blocker fixes:
  OCR fallback/deadline, HTML entities, probe scoring isolation, LLM parsing, eval.sh override
  secret handling, logging redaction, `SystemInfo.llm` type)**.

## Decisions made (append-only; full list in `state/session-state.json`)
- Provider: generic `OpenAICompatibleProvider` via env (`LL_LLM_API_STYLE=chat_completions|responses`,
  `LL_LLM_EXTRA_HEADERS`, `LL_LLM_SESSION_ID`, `LL_LLM_API_KEY`); local Qwen3-4B via llama.cpp stays
  the default; no vendor hardwired.
- OCR engines: `LL_OCR_ENGINE=rapidocr` (default) | `glm_ocr` | `paddleocr_vl`, per-page
  `LL_OCR_ENGINE_FALLBACK` default `rapidocr` (blank disables); RapidOCR kept default (best accuracy,
  spatial row/column geometry, 2.8–6.2× faster); ADR-0006 extends ADR-0002, does not supersede it.
- GLM HTML-table fix (`d66ea47`): 0/45 → 22/45 synthetic tables; PaddleOCR-VL emits cell-per-line
  (2/45 tables) and needs a layout pipeline.
- Responses strict schema (`85b06df`): `responses_strict_schema()` enumerates `field_refs` and sets
  `additionalProperties: false` everywhere; probe accepted HTTP 200; Muse v2 still only 2 hybrid
  invocations → **incomplete pass, unresolved; cloud iteration stopped**.
- Benchmark outcome: specialist OCR (145 docs) RapidOCR wins; cloud text LLMs (180-doc sample)
  DeepSeek 0.7063/0.7968/table 60/90 with 33 hybrid invocations, Muse v2 0.6793/0.7763/table 59/90
  with 2, vs local Qwen P7 baseline 0.797/0.859/71.1% with 126 — cloud passes not comparable.
  Vision probes: DeepSeek 2/30 completed (28 `empty_content`), Muse v2 0/30 (30 `empty_content`;
  pre-fix 30× HTTP 400).
- Holds honored: raw JSON/logs local-only under `/var/tmp/opencode/v11/`; no env contents, no
  secrets, no datasets/models committed; no code edits; no push.
- Panel blocker fixes (`9990c85`): R1 OCR fallback-chain exhaustion now raises `PipelineError`
  `TIMEOUT`/`OCR_ENGINE_ERROR` and generic RapidOCR runtime errors are fallback reasons; one
  per-page deadline (70% primary reserve) shared by primary/fallback; HTML entities decoded after
  tag stripping (+ NBSP→space + unclosed `<td>/<tr>` handling); vision-probe scoring exceptions
  recorded as `phase=score` `SCORE_ERROR` and remaining docs still scored/output written/exit 1;
  LLM Responses prefers content parts over duplicate `text` and chat accepts list-form content;
  `scripts/eval.sh` keeps literal `${POSTGRES_PASSWORD}` in compose override for compose
  interpolation, `chmod 600`, EXIT-trap `rm`; redaction adds `ocr_vlm_api_key`,
  `llm_extra_headers`, `llm_session_id`; `types.ts` `SystemInfo.llm` (`LlmInfo`, all string per
  `schemas.py` `LlmInfoOut`). Docs: README 315→377, EVALUATION benchmark-code-through-`85b06df`
  label + post-benchmark hardening note (numbers unchanged), RUNBOOK HISTORICAL spec label,
  AI_DISCLOSURE GLM-OCR (MIT) / PaddleOCR-VL (Apache-2.0, 1.6 GGUF llama.cpp tested artifact).
- Gate evidence at `9990c85`: full API suite 377 passed, ruff clean, mypy clean, eval drift OK,
  delivery_check --local 84 checks, web `tsc --noEmit` exit 0; logs retained under
  `/var/tmp/opencode/v11/gate-*.log`. Web unit/e2e skipped: diff has no `apps/web` behavior
  change (type-only `SystemInfo.llm` field; typecheck passed). Panel status: R1/R2/Q2 fixes
  landed, **rerun pending**.

## Risks / open questions
- Cloud incomplete-pass root cause unresolved (worker logs torn down; diagnostic probe saw
  `llm_transport_error:DecodingError` on DeepSeek HTTP 200 responses at 1536/4096 tokens and Muse
  pre-fix HTTP 400 `additionalProperties`). Vision empty-content cause unresolved.
- GLM Ollama runtime note (~291 s/page, run-lane report) has no retained artifact — marked
  unverified in EVALUATION; llama.cpp logs show ≈3.0 s model load / ≈3.3 s first request.
- Single seed-42 runs, no repeats/CIs; specialist OCR tests ran against local host vision servers.
- Lane-reported subset test counts (46+49 / 60 / 39 / 20 / 74) did not match the verified HEAD
  `85b06df` counts (below); docs/state use the verified counts. `tests/test_schema.py` does not
  exist in this repo.
- v1.1 panel verdicts received on tip `20cc825`: R1 correctness rerun APPROVE, R2 contract/security
  rerun APPROVE, Q1 scope APPROVED, Q2 evidence rerun APPROVED, R3 fresh confirmation APPROVE —
  zero blockers (nits recorded as optional follow-ups only). No benchmark rerun; numbers unchanged
  as measured.

## Blockers
- None. v1.1 merged fast-forward to `main` (`d294ff0..20cc825`) and pushed; parallel panel all
  APPROVE (5 lanes), zero blockers. Post-push CI + live `delivery_check` verification remains with
  the orchestrator (pending at commit time — verified post-push by orchestrator).

## Next actions (ordered, first action explicit)
1. Orchestrator: verify post-push CI run on `main` + `bash scripts/delivery_check.sh --live`
   outcome and record both in the final report (no code changes regardless of outcome).
2. Optional follow-ups only (all non-blocking, from the v1.1 panel): legacy password-expansion
   pattern still present in `scripts/walkthrough.sh:95` and `scripts/smoke_extract.sh:42`
   (pre-existing, out of v1.1 diff scope); dead helper `_remaining_page_budget` in `ai/ocr.py`
   (no callers); reasoning-only Responses test suggestion; remote cache identity excludes endpoint
   host (ADR-0006 workaround: bump `ocr_vlm_prompt_version`).
3. If cloud/vision work is revisited: retain worker logs before stack teardown, re-diagnose the
   `DecodingError` / empty-content failures, re-run with repeats before any comparative claim.

## Uncommitted files
- Close commit on `main` (docs/state only, on top of merge commit `20cc825`):
  `state/session-state.json` (decisions + next_actions appended), `state/handoff/latest.md`,
  `docs/activeContext.md`; no code/test/config edits.
- Earlier v1.1 docs/evidence commit (now on `main` via FF): `README.md`, `docs/EVALUATION.md`,
  `docs/evidence/v11/RUNBOOK.md`, `docs/AI_DISCLOSURE.md`, `docs/activeContext.md`,
  `state/handoff/latest.md`, `state/session-state.json`.
- Code/runtime artifacts: none (raw artifacts and gate logs stay under `/var/tmp/opencode/v11/`).

## Verification table (claim → evidence)
| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| RapidOCR specialist OCR (145 docs) | raw `/var/tmp/opencode/v11/ocr-rapidocr-sroie100-synth45-raw.json` (def371d); metrics via `eval.harness.metrics.aggregate_results` + `eval.harness.report._macro/_macro_f1` | 145 docs (100 SROIE + 45 synthetic), 145 completed, 0 failures; SROIE 0.2025 / 0.2152; synthetic 0.9972 / 0.9972; table 44/45; wall 185.37 s; processing p50/p95 2230/4439 ms |
| PaddleOCR-VL specialist OCR | raw `ocr-paddle-sroie100-synth45-raw.json` (def371d), same computation | 145/145 completed; SROIE 0.0400 / 0.0675; synthetic 0.8663 / 0.8740; table 2/45; wall 1152.54 s |
| GLM-OCR post-fix (glm2) | raw `ocr-glm2-sroie100-synth45-raw.json` (d66ea47), same computation | 145/145 completed; SROIE 0.1958 / 0.2022; synthetic 0.4916 / 0.6516; table 22/45; wall 522.18 s |
| GLM-OCR pre-fix (0/45 table) | raw `ocr-glm-sroie100-synth45-raw.json` (def371d) | 145/145 completed; table 0/45; synthetic 0.4888 / 0.6496; wall 675.86 s |
| DeepSeek V4.1 Flash cloud text pass | raw `cloud-deepseek-v4.1-flash-raw.json` (d66ea47) | 180/180 completed, 0 failures; providers `deterministic` 147, `hybrid` 33; 0.7063 / 0.7968; table 60/90; wall 1760.09 s; **incomplete** |
| Muse Ember 1.1 v2 cloud text pass | raw `cloud-muse-ember-1.1-v2-raw.json` (85b06df) | 180/180 completed, 0 failures; providers `deterministic` 178, `hybrid` 2; 0.6793 / 0.7763; table 59/90; wall 948.67 s; **incomplete** |
| Muse pre-fix cloud pass | raw `cloud-muse-ember-1.1-raw.json` (d66ea47) | 180/180 completed, 0 failures, 0 `hybrid` provider rows (all deterministic); schema 400 diagnosis in `probe_full_worstchunk.out`/`probe_muse_schema.out` |
| Local Qwen P7 baseline citation | `docs/EVALUATION.md` rendered block (`EVAL_RESULTS_START..END`, commit 004dc20) | 0.797 / 0.859 / table 71.1%, 126 hybrid + 54 deterministic-only (cited, not recomputed) |
| Vision probes | raw `vision-deepseek-sroie30.json` (d66ea47), `vision-muse-sroie30-v2.json` (85b06df), `vision-muse-sroie30.json` (d66ea47); logs `vision-*.log` | DeepSeek 2/30 completed, 28 `PARSE_ERROR`/`empty_content`; Muse v2 0/30, 30 `empty_content`; Muse pre-fix 0/30, 30 `HTTP_400` |
| Subset tests — LLM + vision probe | `cd apps/api && uv run python -m pytest tests/test_llm.py tests/test_vision_probe.py -q` @85b06df | exit 0 — **53 passed** |
| Subset tests — OCR VLM + OCR + LLM | `cd apps/api && uv run python -m pytest tests/test_ocr_vlm.py tests/test_ocr.py tests/test_llm.py -q` @85b06df | exit 0 — **67 passed** |
| Subset tests — eval | `cd apps/api && uv run python -m pytest tests/test_eval_harness.py tests/test_plan7_eval_fixes.py tests/test_eval_v11.py -q` @85b06df | exit 0 — **24 passed** |
| Subset tests — vision probe | `cd apps/api && uv run python -m pytest tests/test_vision_probe.py -q` @85b06df | exit 0 — **10 passed** |
| Lint | `cd apps/api && uv run ruff check .` @85b06df | exit 0 — `All checks passed!` |
| Benchmark pass execution | logs `ocr-rapidocr.log`, `ocr-paddle.log`, `ocr-glm.log`, `ocr-glm2.log`, `cloud-deepseek.log`, `cloud-muse.log`, `cloud-muse2.log` | each ends `== EVAL V11 PASS OK kind=ocr|cloud label=…`; vision probe logs end `EXIT=1` (unexpected failures) |
| Docs/evidence scope (`9990c85` fix) | docs commit diff | only `README.md`, `docs/EVALUATION.md` (v1.1 label/note outside rendered block), `docs/evidence/v11/RUNBOOK.md`, `docs/AI_DISCLOSURE.md`, `docs/activeContext.md`, `state/handoff/latest.md`, `state/session-state.json`; no benchmark numbers/rendered block changes |
| Panel-fix targeted tests | `cd apps/api && uv run pytest -q tests/test_ocr_vlm.py tests/test_llm.py tests/test_vision_probe.py tests/test_security_observability.py tests/test_eval_v11.py tests/test_ocr.py` @9990c85 | exit 0 — **110 passed** (17.32 s) |
| Full API suite | `cd apps/api && uv run pytest -q 2>&1 \| tee /var/tmp/opencode/v11/gate-full-pytest.log` @9990c85 | exit 0 — **377 passed** in 81.87 s |
| Ruff | `cd apps/api && uv run ruff check . 2>&1 \| tee /var/tmp/opencode/v11/gate-ruff.log` @9990c85 | exit 0 — `All checks passed!` |
| Mypy | `cd apps/api && uv run mypy ledgerlens 2>&1 \| tee /var/tmp/opencode/v11/gate-mypy.log` @9990c85 | exit 0 — `Success: no issues found in 69 source files` |
| Eval drift guard | `uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md 2>&1 \| tee /var/tmp/opencode/v11/gate-drift.log` | exit 0 — `EVAL CHECK OK: docs/EVALUATION.md results block matches eval/reports/eval-latest.json` |
| Delivery checks (local) | `bash scripts/delivery_check.sh --local 2>&1 \| tee /var/tmp/opencode/v11/gate-delivery.log` | exit 0 — `DELIVERY CHECK OK (84 checks passed)` |
| Web typecheck | `cd apps/web && npm run typecheck 2>&1 \| tee /var/tmp/opencode/v11/gate-web-typecheck.log` | exit 0 — `tsc --noEmit` (touched `types.ts` type-only field) |
| Web unit/e2e + benchmark reruns | skipped | no `apps/web` behavior change (type-only `SystemInfo.llm`), no benchmark reruns/cloud calls per bounds |
| Review panel — R1 correctness (rerun) | parallel panel lane on `feat/v1.1-provider-vision` tip `20cc825` | **APPROVE** (zero blocking findings) |
| Review panel — R2 contract/security (rerun) | parallel panel lane on tip `20cc825` | **APPROVE** (zero blocking findings; nit: legacy password-expansion pattern in `scripts/walkthrough.sh:95`, `scripts/smoke_extract.sh:42` — pre-existing, out of v1.1 diff scope) |
| Review panel — Q1 scope | parallel panel lane on tip `20cc825` | **APPROVED** (verbatim scope, no scope creep, holds honored) |
| Review panel — Q2 evidence (rerun) | parallel panel lane on tip `20cc825` | **APPROVED** (requirements mapped to runnable checks/artifacts) |
| Review panel — R3 fresh confirmation | parallel panel lane on tip `20cc825` | **APPROVE** (zero blocking findings) |
| Non-blocking follow-ups (panel nits) | recorded in `state/session-state.json`, not code-changed in v1.1 close | legacy password-expansion pattern `scripts/walkthrough.sh:95` / `scripts/smoke_extract.sh:42` (pre-existing); dead helper `_remaining_page_budget` (`ai/ocr.py`, no callers); reasoning-only Responses test suggestion; remote cache identity excludes endpoint host (ADR-0006 workaround: bump `ocr_vlm_prompt_version`) |
| Preflight + fast-forward merge | `git status --short --branch`; `git rev-parse HEAD main origin/main`; `git fetch origin main`; `git merge-base --is-ancestor origin/main main`; `git merge-base --is-ancestor main feat/v1.1-provider-vision`; `git checkout main && git merge --ff-only feat/v1.1-provider-vision` | preflight clean: `origin/main` == local `main` == `d294ff0` (ancestor check exit 0), FF_OK; merge output `Updating d294ff0..20cc825 — Fast-forward` (34 files, +5318/−205); new `main` = `20cc825a37454a015cfac1e696bb0b91b0d96211` |
| CI on pushed main | pending at commit time — verified post-push by orchestrator (`gh run list --branch main`) | pending at commit time — verified post-push by orchestrator |
| Live delivery check | pending at commit time — verified post-push by orchestrator (`bash scripts/delivery_check.sh --live`) | pending at commit time — verified post-push by orchestrator |
| Tag v1.0.0 unchanged | pending at commit time — verified post-push by orchestrator (`git ls-remote origin refs/heads/main refs/tags/v1.0.0`) | pending at commit time — verified post-push by orchestrator (tag object `a60b49e…` → `8ecba20`) |
| JSON validation | `python3 -c "import json; d=json.load(open('state/session-state.json')); print(len(d['decisions']), len(d['open_risks']), len(d['next_actions']), len(d['artifacts']), d['phase'])"` | JSON OK `75 24 15 52 P8-complete` |

## Screenshots / artifacts
- Gate logs (retained local-only): `/var/tmp/opencode/v11/gate-full-pytest.log` (377 passed),
  `gate-ruff.log`, `gate-mypy.log`, `gate-drift.log`, `gate-delivery.log` (84 checks),
  `gate-web-typecheck.log`.
- Raw benchmark artifacts (local-only, not committed): `/var/tmp/opencode/v11/` — OCR raws
  (`ocr-rapidocr|paddle|glm2-sroie100-synth45-raw.json`, pre-fix `ocr-glm-…`), cloud raws
  (`cloud-deepseek-v4.1-flash-raw.json`, `cloud-muse-ember-1.1[-v2]-raw.json`), vision raws
  (`vision-{deepseek,muse}-sroie30*.json`), probes (`probe_full_worstchunk.out`,
  `probe_muse_schema.out`), engine logs (`llama-glm*.log`).
- Runbook: `docs/evidence/v11/RUNBOOK.md` (Status: executed; result table; commands unchanged;
  vision-probe spec block labelled HISTORICAL).
- New ADR: `docs/adr/0006-selectable-ocr-engines-and-provider.md`.
- Code/tests commit: `9990c85` (12 files changed, 513 insertions / 45 deletions).

## Next session signposts
- Branch/tip: `main` @ merge `20cc825` + close-out commit (fast-forward `d294ff0..20cc825`),
  pushed as `git push origin main`; tag `v1.0.0` untouched at `8ecba20`.
- State: `state/session-state.json` (decisions/next-actions appended; phase unchanged
  `P8-complete`).
- Handoff: `state/handoff/latest.md` · Context: `docs/activeContext.md` · Changelog: `CHANGELOG.md`.
- Gate logs: `/var/tmp/opencode/v11/gate-{full-pytest,ruff,mypy,drift,delivery,web-typecheck}.log`.
- Docs: `docs/EVALUATION.md` § "v1.1 ablation — selectable OCR engines and cloud providers
  (2026-12-24)" · `docs/PIPELINES.md` §4/§6.4 · `docs/AI_DISCLOSURE.md` §3 · ADR-0006 ·
  `docs/evidence/v11/RUNBOOK.md`.
- First action: orchestrator records post-push CI conclusion + `delivery_check --live` result in
  the final report; optional follow-ups only (non-blocking).
- Holds: raw artifacts/env contents/secrets/datasets/models never committed; no force-push; no
  tag operations; rendered EVALUATION block and `eval-latest.json` untouched; no benchmark reruns
  or live cloud calls.
