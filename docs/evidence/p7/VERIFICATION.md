# Plan 7 Verification — evaluation corpus, harness, reports, benchmarks

Status: **PASS** (2026-12-24) · Plan: `docs/plans/07-evaluation-benchmarks.md` (done)

## Commands run

| Step | Command | Artifact / result |
|---|---|---|
| Full deterministic evaluation | `bash scripts/eval.sh --suite all --llm` (deterministic pass) | log `/var/tmp/opencode/p7-eval-all.log`; raw `/var/tmp/opencode/p7-eval/all-20261224-020420/deterministic-raw.json`: **555 completed, 0 failures, 5 expected hostile rejections** |
| Hybrid evaluation | hybrid pass rerun after prompt-injection redaction fix (`eval.harness run --suite all --mode hybrid --hybrid-sample`) | log `/var/tmp/opencode/p7-eval-hybrid-v2.log`; raw `…/all-20261224-020420/hybrid-raw-v2.json`: **180 completed, 0 failures** (126 hybrid + 54 deterministic-only); 5/5 injection docs clean |
| Final report merge | `uv run --project apps/api python -m eval.harness merge …` | `eval/reports/eval-20261224-020420/report.json`, `eval/reports/eval-latest.json`, `summary.md`, `docs/assets/eval/*.png`, rendered block in `docs/EVALUATION.md` |
| Report drift guard | `uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md` | `EVAL CHECK OK` (final log `/var/tmp/opencode/p7-final-doc-check.log`; also gate step 4) |
| OCR preprocess ablation | `cd apps/api && uv run python ../../scripts/preprocess_ablation.py` | `eval/reports/preprocess-ablation.json`: 30 scanned docs, on = 99.57% scalar / 96.67% table exact / 0.749 s/doc; off = 100% scalar / 33.33% table exact / 0.697 s/doc |
| Benchmarks | `bash scripts/bench.sh` | `eval/reports/perf-20261224-045711.json` → `docs/BENCHMARKS.md`, `--check` verified |
| Final gate | `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/eval.sh --suite smoke" "bash scripts/bench.sh" "uv run --project apps/api python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md"` | **PASS 4/4** — log `/var/tmp/opencode/gates/gate-20261224-045455.log` |

## Claim → evidence

| Claim | Evidence | Observed |
|---|---|---|
| Backend lint/types/tests | gate step 1 | ruff `All checks passed!`; mypy `Success: no issues found in 68 source files`; pytest **311 passed** (44.89 s) |
| Eval smoke | gate step 2 | `bash scripts/eval.sh --suite smoke` → `EVAL SMOKE OK` (`/var/tmp/opencode/p7-eval/smoke-20261224-045551/smoke-report.json`) |
| Synthetic corpus / harness | `eval/synth/generate.py`, `test_eval_corpus.py`, `test_eval_metrics.py` | 12 core smoke / 150 core full invoices, 10 layouts, 30 pairs (12 perturbed negative docs), 45 scanned docs with unique perceptual hashes, 5 injection docs, 5 hostile/edge; fixed 180-doc hybrid sample (120 public + 60 synthetic) |
| Extraction metrics | `eval/reports/eval-latest.json`, `docs/EVALUATION.md` | deterministic 555 completed: macro exact 0.667, F1 0.766; synthetic deterministic exact 0.999 / table 99.4%; hybrid 180 completed: macro exact 0.797, F1 0.859 (same 180-doc sample deterministic 0.679 / 0.776; ablation table exact 40.1% → 43.5%) |
| Hallucination / injection | report + `test_plan7_eval_fixes.py` | deterministic 0/52 explicit-null slots; hybrid 0/17; **0 leaks across 5 injection docs** (both passes; hybrid v2 after redaction fix) |
| Validation | report | deterministic detection **48/48**, FPR **1/72 (1.4%)**; hybrid **14/14**, FPR **2/23 (8.7%)**; only clean false positives are OCR-noisy `synth-074` (both) and `synth-078` (hybrid) `SUBTOTAL_MISMATCH`/`INVALID_FIELD_FORMAT` |
| Reconciliation | report | 30 pairs, 6 perturbed negatives: P/R/F1/accuracy **1.0** |
| Search evaluation | report (`eval/search_eval_synth.json` = 36 queries) | keyword MRR 0.9398 / nDCG@10 0.9503; semantic 0.7806 / 0.7086; hybrid 0.8715 / 0.8042; hybrid+rerank 0.9167 / 0.8747; p95 wall 30.6 / 35.3 / 59.7 / 1412.0 ms |
| Performance | `eval/reports/perf-20261224-045711.json`, `docs/BENCHMARKS.md` | 1000-page API median **2.86 s** (range 2.63–2.87; 3 runs); OCR warm **2.12 p/s** (median of 3, range 2.086–2.129); API docs p95 47.89 ms; search keyword/hybrid p95 66.78 / 72.16 ms; upload ack p95 17.04 ms; 200-doc batch **200/200 in 6.94 s** (28.83 docs/s); peak RSS 636 MB |
| Charts visual review | `docs/evidence/p7/SCREENSHOT-REVIEW.md`; `@observer` session `ses_d5ae7224effew5OSwP3EVEbbFH` | initial FAIL → fixed labels/zero bars/corpus names → **PASS** |
| Holds honored | `git ls-files` audit, `.gitignore`, `git status` | no `eval/data`, `deploy/.env`, models, or secrets tracked; synthetic generator/query/tests committed, generated corpus gitignored; compose stack down; llama stopped; no remote push |
| Review panel | `docs/evidence/p7/VERIFICATION.md` → Review panel | (updated below after panel) |

## Review panel

(pending dispatch)

## Notes

- The full run was executed once end-to-end, then the hybrid pass was rerun after the P7-discovered
  prompt-injection redaction fix; both raw passes and the final merged report are cited above.
  The committed report is the rerun merge with `git_commit: 83d548e` (code tree after all fixes).
- Raw public datasets and generated synthetic files remain under gitignored `eval/data/` and are
  never committed. Only the generator, query set, tests and measured report artifacts are tracked.
