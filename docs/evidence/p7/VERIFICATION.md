# Plan 7 Verification — evaluation corpus, harness, reports, benchmarks

Status: **PASS** (2026-12-24) · Plan: `docs/plans/07-evaluation-benchmarks.md` (DONE)

## Commands run

| Step | Command | Artifact / result |
|---|---|---|
| Full deterministic evaluation | `bash scripts/eval.sh --suite all --llm` (deterministic pass; synthetic subset rerun after TIFF/GT-metric fixes) | log `/var/tmp/opencode/p7-eval-all.log`; combined raw `/var/tmp/opencode/p7-eval/all-20261224-020420/deterministic-raw-v3.json`: **555 completed, 0 failures, 5 expected hostile rejections**; 185 synthetic docs (`deterministic-synthetic-v3.json`) include 5 TIFF scans |
| Hybrid evaluation | hybrid rerun after prompt-injection redaction fix (`eval.harness run --suite all --mode hybrid --hybrid-sample`) | log `/var/tmp/opencode/p7-eval-hybrid-v2.log`; raw `…/hybrid-raw-v2.json`: **180 completed, 0 failures** (126 live-Qwen hybrid + 54 deterministic-only); 5/5 injection docs clean |
| Final report merge | `uv run --project apps/api python -m eval.harness merge --deterministic …/deterministic-raw-v3.json --hybrid …/hybrid-raw-v2.json …` | `eval/reports/eval-20261224-020420/report.json`, `eval/reports/eval-latest.json`, `summary.md`, `docs/assets/eval/*.png`, rendered block in `docs/EVALUATION.md` (report commit `7f64f73`) |
| Report drift guard | `uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md` | `EVAL CHECK OK` (`/var/tmp/opencode/p7-final-doc-check.log`; gate step 4) |
| OCR preprocess ablation | `cd apps/api && uv run python ../../scripts/preprocess_ablation.py` | `eval/reports/preprocess-ablation.json` (30 scanned docs across PDF/JPG/PNG/TIFF): on = 99.57% scalar / **96.67%** table exact / 0.669 s/doc; off = 100% scalar / **23.33%** table exact / 0.610 s/doc |
| Benchmarks | `bash scripts/bench.sh` | `eval/reports/perf-20261224-051219.json` → `docs/BENCHMARKS.md`, `--check` verified |
| Final gate | `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/eval.sh --suite smoke" "bash scripts/bench.sh" "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md"` | **PASS 4/4** — log `/var/tmp/opencode/gates/gate-20261224-051045.log` |

## Claim → evidence

| Claim | Evidence | Observed |
|---|---|---|
| Backend lint/types/tests | gate step 1 | ruff `All checks passed!`; mypy `Success: no issues found in 68 source files`; pytest **315 passed** (44.78 s) |
| Eval smoke | gate step 2 | `EVAL SMOKE OK` (`/var/tmp/opencode/p7-eval/smoke-20261224-051143/smoke-report.json`) |
| Synthetic corpus / harness | `eval/synth/generate.py`, `test_eval_corpus.py`, `test_eval_metrics.py`, `test_eval_harness.py` | 150 core full invoices, 10 layouts, 45 scanned (15 PDF + 15 JPG + 10 PNG + 5 TIFF), 30 pairs (6 perturbed), 5 injection, 5 hostile/edge; fixed 180-doc hybrid sample (120 public + 60 synthetic) |
| Extraction metrics | `eval/reports/eval-latest.json`, `docs/EVALUATION.md` | deterministic 555 completed: macro exact 0.667, F1 0.766; synthetic deterministic 0.999 / table 99.4%; hybrid 180 completed: macro exact 0.797, F1 0.859 (shared 180-doc sample deterministic 0.679 / 0.776); full-five-field line-item GT table exact 63.9% det / 71.1% hybrid; ablation table exact 65.6% → 71.1% |
| Hallucination / injection | report + `test_plan7_eval_fixes.py` | deterministic 0/52 explicit-null slots; hybrid 0/17; **0 leaks across 5 injection docs** (hybrid v2 after redaction fix) |
| Validation | report | deterministic detection **64/64**, FPR **1/72 (1.4%)**; hybrid **27/27**, FPR **2/23 (8.7%)**; pair sources counted once in detection, all pair docs excluded from clean FPR; only clean false positives are OCR-noisy `synth-074` and (hybrid) `synth-078` |
| Table exact GT rule | `test_eval_metrics.py::test_table_exact_ignores_fields_absent_from_gt` | predicted extra fields absent from GT do not fail table exact; partial-GT CORD/ConfBench excluded from table-exact denominator (visible as `—`) |
| Reconciliation | report | 30 pairs, 6 perturbed negatives: P/R/F1/accuracy **1.0** |
| Search evaluation | report (`eval/search_eval_synth.json` = 36 queries, 185-doc corpus) | keyword MRR 0.9350 / nDCG@10 0.9189; semantic 0.7806 / 0.7086; hybrid 0.8840 / 0.7989; hybrid+rerank 0.9167 / 0.8774; p95 wall 26.93 / 37.49 / 54.76 / 1385.53 ms |
| Performance | `eval/reports/perf-20261224-051219.json`, `docs/BENCHMARKS.md` | 1000-page API median **2.86 s** (range 2.63–2.86; 3 runs); OCR warm **2.135 p/s** (median of 3, range 2.114–2.161); API docs p95 49.75 ms; search keyword/semantic/hybrid p95 134.67 / 55.1 / 75.88 ms; upload ack p95 15.65 ms; 200-doc batch **200/200 in 5.49 s** (36.43 docs/s); peak RSS 635.8 MB |
| Charts visual review | `docs/evidence/p7/SCREENSHOT-REVIEW.md`; `@observer` session `ses_d5ae7224effew5OSwP3EVEbbFH` | initial FAIL → labels/zero bars/corpus names fixed → **PASS** (4 charts) |
| Holds honored | `git ls-files` audit, `.gitignore`, `git status` | no `eval/data`, `deploy/.env`, models, or secrets tracked; generator/query/tests/reports committed; generated corpus gitignored; compose stack down; llama stopped; no remote push |
| Review panel | below | R2 APPROVED, Q2 APPROVED; R1/Q1 changes addressed → re-review below |

## Scope waiver / discovered fixes

Plan 7 did not list production files under Modified, but executing the evaluation exposed real
defects that blocked the approved runs; they were fixed under P7 (no web changes, no new product
features):
- Celery prefork OCR children are daemonic → skip process pool, use watchdog path (`ocr.py`).
- Real LLM queue wait inside a Celery task requires `allow_join_result()` (`llm.py`).
- Instruction-like untrusted lines were visible to the LLM/evidence resolver → line-level
  redaction in `sanitize_untrusted` (`prompting.py`), with updated prompt/injection tests.
- Tabular label gaps (`Receipt No`, `Date of Issue`, `Issued By`, `HST`, `Total Payable`, etc.).
- Mixed `None`/str line-item sort key crash in eval metrics.
These were explicitly recorded in `CHANGELOG.md`, `docs/EVALUATION.md`, `state/session-state.json`
and this evidence file rather than silently absorbed. No P8/CI work was pulled in.

## Review panel

- R1 (reviewer, correctness/stats): round 1 **CHANGES_REQUESTED** (GT-absent fields in
  table-exact; validation scope excluded paired sources but docs said otherwise) → fixed
  GT-aware table exact + versioned eligibility, paired-source detection scope, TIFF corpus,
  updated docs/tests → (re-review result below).
- R2 (reviewer, contract/security/reproducibility): **APPROVED** with non-blocking notes → fixed
  run exits non-zero on unexpected failures, cleanup flags set before start, token via
  `LL_EVAL_TOKEN` env, seed propagated, relative query path; injection heuristic residual
  documented.
- Q1 (requirements, verbatim scope): round 1 **CHANGES_REQUESTED** (missing synthetic TIFF;
  test filename; production-fix scope waiver) → added 5 TIFF scans (query set regenerated,
  synthetic pass re-run), added `test_eval_harness.py`, documented waiver above → (re-review
  result below).
- Q2 (requirements, acceptance/evidence): **APPROVED** after checking metrics vs report/gate
  artifacts.
- Fresh confirmation lane: (pending final commit).
