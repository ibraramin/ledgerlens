# Session handoff — 2026-12-24 (post-v1.0.0 v1.1 branch: docs stage)

## Objective (this session)
Document the v1.1 work on branch `feat/v1.1-provider-vision` (generic OpenAI-compatible LLM
provider, selectable GLM-OCR/PaddleOCR-VL engines with per-page fallback, HTML-table fix, strict
Responses schema, vision-probe harness and benchmark ablation incl. incomplete cloud passes) in
LedgerLens docs/state, read-code-first, verifying every number from the raw JSON artifacts under
`/var/tmp/opencode/v11/`. No code changes; no `eval-latest.json` / rendered EVALUATION block edits;
no push.

## Phase / plan
- Phase: **P8-complete** (v1.1 is post-release work on branch `feat/v1.1-provider-vision`; not a
  phase change) · Plan: none (branch work; runbook `docs/evidence/v11/RUNBOOK.md`)
- Repo `/home/shafin/projects/ledgerlens`, branch `feat/v1.1-provider-vision`, code HEAD
  `85b06df` (+ this docs/state commit); remote not pushed. Tag `v1.0.0` remains at `8ecba20` on
  `main`. Deadline 2026-12-27.
- Code commits on branch: `70329de` (generic provider config), `cc1e156` (selectable OCR engines +
  fallback), `e37c761` (eval prep + runbook), `def371d` (cloud vision probe), `d66ea47`
  (HTML-table fix), `85b06df` (strict Responses schema).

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

## Blockers
- None for docs; orchestrator next stage (full-suite gate, review panel, merge/push) remains.

## Next actions (ordered, first action explicit)
1. Orchestrator: run full-suite gate on the branch tip and dispatch the parallel review panel
   (≥2 `@reviewer` + ≥2 `@requirements-reviewer`); reconcile findings; then merge/push per plan.
2. If cloud/vision work is revisited: retain worker logs before stack teardown, re-diagnose the
   `DecodingError` / empty-content failures, re-run with repeats before any comparative claim.
3. Optional: add a page-layout/row-assembly stage for GLM-OCR/PaddleOCR-VL before considering them
   beyond opt-in.

## Uncommitted files
- Docs/state commit (this stage) on `feat/v1.1-provider-vision`: `docs/EVALUATION.md` (new v1.1
  section only, outside `EVAL_RESULTS`), `README.md`, `docs/PIPELINES.md`, `docs/AI_DISCLOSURE.md`,
  `docs/adr/0006-selectable-ocr-engines-and-provider.md` (new), `docs/evidence/v11/RUNBOOK.md`,
  `CHANGELOG.md`, `state/session-state.json`, `state/handoff/latest.md`, `docs/activeContext.md`.
- Code/runtime artifacts: none (raw artifacts stay under `/var/tmp/opencode/v11/`).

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
| Docs-only scope | this commit's diff | only `docs/`, `README.md`, `CHANGELOG.md`, `state/`, `docs/adr/0006…`; no code, no `eval-latest.json`, rendered EVALUATION block untouched |
| Full-suite gate | **not run in this docs stage** | **pending — orchestrator** |
| Review panel | **not dispatched in this docs stage** | **pending — orchestrator** |
| JSON validation | `python3 -c "import json; d=json.load(open('state/session-state.json')); print(...)"` | JSON OK 73 13 51 phase=P8-complete |

## Screenshots / artifacts
- Raw benchmark artifacts (local-only, not committed): `/var/tmp/opencode/v11/` — OCR raws
  (`ocr-rapidocr|paddle|glm2-sroie100-synth45-raw.json`, pre-fix `ocr-glm-…`), cloud raws
  (`cloud-deepseek-v4.1-flash-raw.json`, `cloud-muse-ember-1.1[-v2]-raw.json`), vision raws
  (`vision-{deepseek,muse}-sroie30*.json`), probes (`probe_full_worstchunk.out`,
  `probe_muse_schema.out`), engine logs (`llama-glm*.log`).
- Runbook: `docs/evidence/v11/RUNBOOK.md` (Status: executed; result table; commands unchanged).
- New ADR: `docs/adr/0006-selectable-ocr-engines-and-provider.md`.

## Next session signposts
- Branch/tip: `feat/v1.1-provider-vision` @ docs/state commit (parent `85b06df`), not pushed.
- State: `state/session-state.json` (decisions/risks/next-actions/artifacts appended; phase
  unchanged `P8-complete`).
- Handoff: `state/handoff/latest.md` · Context: `docs/activeContext.md` · Changelog: `CHANGELOG.md`.
- Docs: `docs/EVALUATION.md` § "v1.1 ablation — selectable OCR engines and cloud providers
  (2026-12-24)" · `docs/PIPELINES.md` §4/§6.4 · `docs/AI_DISCLOSURE.md` §3 · ADR-0006 ·
  `docs/evidence/v11/RUNBOOK.md`.
- First action: orchestrator full-suite gate + parallel review panel, then merge/push decision.
- Holds: raw artifacts/env contents/secrets/datasets/models never committed; no push from this
  stage; rendered EVALUATION block and `eval-latest.json` untouched.
