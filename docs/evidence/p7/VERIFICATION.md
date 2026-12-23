# Plan 7 Verification — evaluation corpus, harness, reports, benchmarks

Status: **PASS** (2026-12-24) · Plan: `docs/plans/07-evaluation-benchmarks.md` (DONE)

## Commands run

| Step | Command | Artifact / result |
|---|---|---|
| Full deterministic evaluation | `bash scripts/eval.sh --suite all --llm` (deterministic pass; synthetic subset rerun after TIFF/GT-metric fixes) | logs `/var/tmp/opencode/p7-eval-all.log`; combined raw `/var/tmp/opencode/p7-eval/all-20261224-020420/deterministic-raw-v3.json`: **555 completed, 0 unexpected failures, 5 expected hostile rejections**; 185 synthetic docs (`deterministic-synthetic-v3.json`) include 5 TIFF scans |
| Hybrid evaluation | hybrid rerun after prompt-injection redaction fix (`eval.harness run --suite all --mode hybrid --hybrid-sample`) | log `/var/tmp/opencode/p7-eval-hybrid-v2.log`; raw `…/hybrid-raw-v2.json`: **180 completed, 0 failures** (126 live-Qwen hybrid + 54 deterministic-only); 5/5 injection docs clean |
| Final report merge | `uv run --project apps/api python -m eval.harness merge --deterministic …/deterministic-raw-v3.json --hybrid …/hybrid-raw-v2.json …` | `eval/reports/eval-20261224-020420/report.json`, `eval/reports/eval-latest.json`, `summary.md`, `docs/assets/eval/*.png`, rendered `docs/EVALUATION.md` (report commit `004dc20`) |
| Report drift guard | `uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md` | `EVAL CHECK OK` (`/var/tmp/opencode/p7-final-doc-check.log`) |
| OCR preprocess ablation | `cd apps/api && uv run python ../../scripts/preprocess_ablation.py` | `eval/reports/preprocess-ablation.json`: 30 seeded-random scanned docs (formats: 10 JPG, 9 PDF, 6 PNG, 5 TIFF; IDs recorded): on = 99.57% scalar / **96.67%** table exact / 0.661 s/doc; off = 100% scalar / **23.33%** table exact / 0.604 s/doc |
| Benchmarks | `bash scripts/bench.sh` | `eval/reports/perf-20261224-051746.json` → `docs/BENCHMARKS.md`, `--check` verified |
| Final gate | `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/eval.sh --suite smoke" "bash scripts/bench.sh" "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md"` | **PASS 4/4** — log `/var/tmp/opencode/gates/gate-20261224-051608.log` |

## Claim → evidence

| Claim | Evidence | Observed |
|---|---|---|
| Backend lint/types/tests | gate step 1 | ruff `All checks passed!`; mypy `Success: no issues found in 68 source files`; pytest **315 passed** (46.80 s) |
| Eval smoke | gate step 2 | `EVAL SMOKE OK` (`/var/tmp/opencode/p7-eval/smoke-20261224-051709/smoke-report.json`) |
| Synthetic corpus / harness | `eval/synth/generate.py`, `test_eval_corpus.py`, `test_eval_metrics.py`, `test_eval_harness.py` | 150 core invoices, 10 layouts, 45 scanned (15 PDF + 15 JPG + 10 PNG + 5 TIFF), 30 pairs (6 perturbed), 5 injection, 5 hostile/edge; fixed 180-doc hybrid sample (120 public + 60 synthetic) |
| Extraction metrics | `eval/reports/eval-latest.json`, `docs/EVALUATION.md` | deterministic 555 completed: macro exact 0.667, F1 0.766; synthetic deterministic 0.999 / table 99.4%; hybrid 180 completed: macro exact 0.797, F1 0.859 (shared sample deterministic 0.679 / 0.776); full-five-field line-item GT table exact 63.9% det / 71.1% hybrid; ablation table exact 65.6% → 71.1% |
| Hallucination / injection | report + `test_plan7_eval_fixes.py` | deterministic 0/52 explicit-null slots; hybrid 0/17; **0 leaks across 5 injection docs** (hybrid v2 after redaction fix) |
| Validation | report | deterministic detection **64/64**, FPR **1/72 (1.4%)**; hybrid **27/27**, FPR **2/23 (8.7%)**; pair sources counted once in detection, all pair docs excluded from clean FPR; only clean false positives are OCR-noisy `synth-074` (both) and `synth-078` (hybrid) |
| Table exact GT rule | `test_eval_metrics.py::test_table_exact_ignores_fields_absent_from_gt`; `metrics.py` aggregator | predicted extra fields absent from GT are ignored; table-exact uniformly limited to full five-field GT corpora (InvoiceOCR-Synth + synthetic); CORD/ConfBench partial-GT line items excluded from table-exact denominator |
| Reconciliation | report | 30 pairs, 6 perturbed negatives: P/R/F1/accuracy **1.0** |
| Search evaluation | report (`eval/search_eval_synth.json` = 36 queries, 185-doc corpus) | keyword MRR 0.9350 / nDCG@10 0.9189; semantic 0.7806 / 0.7086; hybrid 0.8840 / 0.7989; hybrid+rerank 0.9167 / 0.8774; p95 wall 26.93 / 37.49 / 54.76 / 1385.53 ms |
| Performance | `eval/reports/perf-20261224-051746.json`, `docs/BENCHMARKS.md` | 1000-page API median **3.12 s** (range 2.91–3.14; 3 runs); OCR warm **2.137 p/s** (median 3, range 2.114–2.148); API docs p95 44.88 ms; search keyword/semantic/hybrid p95 130.86 / 58.16 / 82.56 ms; upload ack p95 15.84 ms; 200-doc batch **200/200 in 15.62 s** (12.8 docs/s); peak RSS 634.5 MB; earlier gate run `…045711/…051219` observed 2.86 s / 2.12–2.135 p/s / 5.49–6.94 s batch (host-load variance reported) |
| Preprocess ablation | `eval/reports/preprocess-ablation.json` | on 99.57% scalar / 96.67% table exact / 0.661 s per doc; off 100% / 23.33% / 0.604 s; selection spans 10 JPG, 9 PDF, 6 PNG, 5 TIFF, IDs recorded in artifact |
| Charts visual review | `docs/evidence/p7/SCREENSHOT-REVIEW.md`; `@observer` `ses_d5ae7224effew5OSwP3EVEbbFH` | round 1 FAIL → fixed labels/zero bars/corpus names/FPR label → final **PASS** (4 charts) |
| Holds honored | `git ls-files` audit, `.gitignore`, `git status` | no `eval/data`, `deploy/.env`, models or secrets tracked; generator/query/tests/reports committed; generated corpus gitignored; compose stack down; llama stopped; no remote push |
| Review panel | below | all lanes final APPROVE; zero unresolved blocking findings |

## Scope waiver / discovered fixes

Plan 7 did not list production files under Modified, but executing the evaluation exposed real
defects that blocked the approved runs; they were fixed under P7 (no web changes, no new product
features) and recorded here/CHANGELOG/EVALUATION/session-state:
- Celery prefork OCR children are daemonic → skip OCR process pool, use watchdog path (`ocr.py`).
- Real LLM queue wait inside a Celery task requires `allow_join_result()` (`llm.py`).
- Instruction-like untrusted lines were visible to LLM/evidence resolver → line-level redaction in
  `sanitize_untrusted` (`prompting.py`) + updated prompt/injection tests.
- Tabular label gaps (`Receipt No`, `Date of Issue`, `Issued By`, `HST`, `Total Payable`, etc.).
- Mixed `None`/str line-item sort key crash in eval metrics.
- Evaluation itself exposed the need for GT-aware table exact, paired-source validation scope,
  TIFF coverage, and unique synthetic perceptual hashes.

## Review panel

| Lane | Agent | Round 1 | Final |
|---|---|---|---|
| R1 correctness/statistics | reviewer (`ses_d5add90fbffey4kJmFasNpNAzE`) | CHANGES_REQUESTED (GT-absent table-exact fields; paired sources excluded from detection while docs said otherwise) | **APPROVE** after GT-aware table exact + validation scope fixes (non-blocking notes addressed: uniform full-schema table-exact eligibility; comment fixed; ablation formats/IDs recorded) |
| R2 contract/security/reproducibility | reviewer (`ses_d5add90f6ffeg6rkKO2GRck1oZ`) | **APPROVED** (non-blocking notes: run exit on failures, cleanup flags, token via env, seed threading, relative query path, injection heuristic residual) | **APPROVED**; all non-blocking code notes implemented except documented heuristic residual |
| Q1 verbatim scope | requirements-reviewer (`ses_d5add90f5ffefFVJdcbG2Zhnri`) | CHANGES_REQUESTED (missing synthetic TIFF; named test file; production-fix waiver) | **APPROVE** after 5 TIFF scans + query sync + `test_eval_harness.py` + explicit waiver section |
| Q2 acceptance/evidence | requirements-reviewer (`ses_d5add90f4ffeqD6HxABGnDI1Qg`) | **APPROVE** | — |
| R3 fresh confirmation | reviewer (`ses_d5ad0cb07ffeTdDRaEIy2a5SQS`) | — | **APPROVE** (fix commits 7f64f73, 32260e4; no new blocker) |
| Q3 fresh confirmation | requirements-reviewer (`ses_d5ad0cb06ffex7kh0EiWfA11FT`) | — | **APPROVE** (final numbers/evidence/gate consistent) |

Zero unresolved blocking findings. Non-blocking residuals recorded in `state/session-state.json`
(public extraction difficulty, hybrid FPR 2/23, rerank p95 1.39 s, heuristic injection redaction,
180-doc hybrid sample, record-0 scoring, n=30 ablation).
