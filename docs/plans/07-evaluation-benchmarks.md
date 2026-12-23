# Plan 7 — Evaluation corpus, harness, metrics, benchmarks

- **Owner:** orchestrator · **Status:** DONE (2026-12-24) · **Est.** 8–9 h + compute
- **North-star link:** brief Task 7 + deliverable 7 — automated tests of processing/OCR/spreadsheet/
  AI/validation/API/failures; evaluation on a labeled dataset with **actual measured** accuracy,
  processing time, success rate, failure rate.
- **Spec refs:** §12 testing, §13 evaluation methodology, §14/§17 deliverables, ADR-0005,
  NORTH-STAR success metrics.

## Refined decisions (approved)
- **Reuse existing data:** `eval/data` already holds the 375 public files + per-subset `gt.json`
  (CORD 100, SROIE 100, InvoiceOCR-Synth 100, ConfBench 75 = 25 originals + 2 degradations; 360
  pages). Do not re-download unless a checksum/file is missing; raw data stays gitignored.
  `eval/datasets/adapters.py` normalizes `gt.json` to canonical fields; absent GT fields are
  excluded from denominators per ADR-0005.
- **Synthetic suite (hold-safe):** deterministic generator `eval/synth/generate.py` (seed 42)
  produces the ≥150-invoice corpus under gitignored `eval/data/synth_suite/`. Only generator,
  spec and tests are committed — **never the generated dataset** (hold: never commit datasets).
- **Run tiers:** full deterministic pass over all 375 public + synthetic core; live-Qwen hybrid on
  a pre-registered seed-42 stratified sample (120 public: 30/corpus, ConfBench 10 originals + 20
  variants; 60 synthetic: 30 digital + 30 scanned/degraded), same sample for deterministic-vs-
  hybrid ablation; OCR preprocess on/off on 30 scanned docs. If a 10-doc warm timing projects all
  375 public hybrid docs in ≤90 min, expand hybrid to all public and report the larger sample.
- **Hallucination metric:** measured only where GT is explicitly null (synthetic suite) plus
  prompt-injection docs; public dataset fields absent from GT are unlabeled, not "known null".
- **Search eval:** 150-doc synthetic corpus, ≥30 labeled multi-relevant queries, MRR/nDCG@10 for
  keyword / semantic / hybrid / hybrid+rerank.
- **Stress/bench:** 1,000-page API + 3-repeat OCR/wall medians + memory; 200-doc mixed-batch
  upload success/throughput; update `scripts/bench_ingest.py`, `scripts/render_benchmarks.py`,
  `scripts/bench_api.py`, regenerate `docs/BENCHMARKS.md`.
- **Reports:** `eval/reports/eval-<ts>/report.json` + `summary.md`, committed
  `eval/reports/eval-latest.json`, PNG charts under `docs/assets/eval/`, rendered results block
  in `docs/EVALUATION.md` with a `--check-report … --doc … --check` drift guard.
- **CI:** provide `scripts/eval.sh --suite smoke` (≤2 min, generated mini-corpus, no LLM);
  defer `.github/workflows` to P8 (no remote yet).

## Scope / files
- New: `eval/__init__.py`, `eval/datasets/adapters.py`, `eval/synth/generate.py`,
  `eval/harness/{__init__,__main__,corpus,metrics,runner,report,charts}.py`,
  `scripts/eval.sh`, `apps/api/tests/test_eval_{metrics,corpus,harness}.py`,
  `docs/EVALUATION.md`, `docs/TESTING.md`, `docs/evidence/p7/*`, `docs/assets/eval/*.png`.
- Modified: `apps/api/pyproject.toml` (eval import path for tests), benchmark scripts,
  `docs/BENCHMARKS.md`, `CHANGELOG.md`, plan/state/handoff. No web or P6 security changes.
- Synthetic corpus: ≥150 base invoices, ≥10 layouts; digital PDF, scanned/degraded PDF, images
  (PNG/JPG/TIFF), XLSX (multi-sheet KV + table, flat), CSV; anomalies mapped to rule codes;
  prompt-injection docs; corrupt/edge files; paired PDF↔XLSX/CSV with 20% perturbed negatives;
  1,000-page PDF.
- Harness: API-driven (`scripts/eval.sh` sources `scripts/lib/ensure_env.sh`, isolated
  `ledgerlens-eval` compose project, rate limits disabled, host llama-server started/stopped when
  asked). Metrics: normalized-exact/fuzzy accuracy, P/R/F1, line-item field F1/exact match,
  explicit-null hallucination + injection leakage, success/failure by error code, validation
  detection/FPR, reconciliation P/R/F1, stage/total timing. Report JSON carries numerators/
  denominators, seed, commit, environment.
- Search: 150-doc synthetic corpus, ≥30 labeled multi-relevant queries, MRR/nDCG@10.
- Reports: method, datasets/licenses/limitations, tables with real numbers, charts, error
  analysis with concrete examples, hallucination findings; `docs/TESTING.md` inventory + commands.

## DoD (runnable)
Full run:
```bash
bash scripts/eval.sh --suite all --llm
```
Exit 0; writes report/latest/charts, renders and checks `docs/EVALUATION.md`; log
`/var/tmp/opencode/p7-eval-all.log`.

Final gate:
```bash
bash scripts/gates/task-gate.sh \
  "bash scripts/api_checks.sh" \
  "bash scripts/eval.sh --suite smoke" \
  "bash scripts/bench.sh" \
  "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md"
```
Expected `GATE PASSED (4 commands)`; ruff/mypy/pytest green (incl. eval tests), `EVAL OK`,
`BENCH OK`, report/doc check clean. Charts reviewed visually by `@observer`; parallel review panel
(≥2 `@reviewer` + ≥2 `@requirements-reviewer`) all lanes APPROVED with zero unresolved blockers.

## Acceptance
- Reports contain real measured numbers (no placeholders), reproducible with seed 42 + commands.
- NORTH-STAR metrics measured: field accuracy/F1, explicit-null hallucination, validation det/FP,
  reconciliation P/R/F1, search MRR/nDCG, 1,000-page time, OCR pages/s with repeat spread, API p95,
  200-doc batch success/failure rate.
- Public datasets listed with license and not redistributed; synthetic generator/spec committed
  and generated corpus kept under gitignored `eval/data/`.
- Failure/error analysis written with concrete examples and limitations.

## Weakest assumption / alternative
- Weakest: cached public data/GT is intact and the pre-registered 180-doc hybrid sample is
  representative enough within the 8 h burst on the 4 GB GPU.
- Alternative: if 10-doc warm timing projects full public hybrid (375 docs) within ~90 min, run
  the full public hybrid set and report the larger sample (harness supports it).

## Blast radius / revert
- R1 — local, reversible: repo files, isolated eval compose project/volumes, host llama-server
  started/stopped, read-only models/datasets; no remote push, no secrets, no web changes.
- Revert: `git -C /home/shafin/projects/ledgerlens revert --no-edit 22786c3..HEAD`; tear down eval
  stack with `docker compose -p ledgerlens-eval -f deploy/docker-compose.yml down -v --remove-orphans`;
  stop llama-server if started. Before committing: `git reset --hard 22786c3`.

## Close evidence (2026-12-24)
- Final gate **PASS 4/4**: `/var/tmp/opencode/gates/gate-20261224-051608.log`
  (`api_checks` **315 tests** ruff/mypy clean; `eval.sh --suite smoke` OK; `bench.sh` BENCH OK;
  eval docs `--check-report` OK). Earlier gate `gate-20261224-045455.log` PASS 4/4.
- Full evaluation report: `eval/reports/eval-latest.json` + `eval/reports/eval-20261224-020420/report.json`
  (deterministic 555 completed / 5 expected failures / 0 unexpected; hybrid 180 completed / 0 failures;
  report commit `004dc20`); details in `docs/EVALUATION.md`, `docs/BENCHMARKS.md`,
  `docs/evidence/p7/{VERIFICATION,SCREENSHOT-REVIEW}.md`.
- Benchmark artifact: `eval/reports/perf-20261224-051746.json` (earlier `…051219.json`, `…045711.json`); preprocess
  ablation `eval/reports/preprocess-ablation.json` (on 96.67% table exact vs off 23.33%; 30 scans
  across PDF/JPG/PNG/TIFF); charts `docs/assets/eval/*.png` (observer PASS).
- Post-panel corrections: GT-aware table exact (partial-GT CORD/ConfBench excluded from table-exact
  denominator; predicted extra fields ignored) and paired-source validation scope (detection
 64/64 deterministic, 27/27 hybrid; clean FPR excludes all paired docs: 1/72 and 2/23); 5 TIFF
  synthetic scans added; 315 backend tests incl. `test_eval_harness.py`.
