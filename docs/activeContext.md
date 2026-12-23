# Active Context (rolling memory)

## Current task
**P7 evaluation corpus/harness/reports/benchmarks DONE (2026-12-24).** Final gate **PASS 4/4**
(`/var/tmp/opencode/gates/gate-20261224-051608.log`): ruff/mypy clean, **315 backend tests**;
`eval.sh --suite smoke` OK; `bench.sh` BENCH OK (`eval/reports/perf-20261224-051746.json` →
`docs/BENCHMARKS.md`); eval docs `--check-report` OK. Full report:
`eval/reports/eval-latest.json` / `eval/reports/eval-20261224-020420/report.json`
(`git_commit: 004dc20`) → `docs/EVALUATION.md`. Review panel R1/R2/R3 + Q1/Q2/Q3 all **APPROVED**
(zero unresolved blockers). **Next: P8 delivery.**

## Project
- Repo: `/home/shafin/projects/ledgerlens` (main, no remote) · Deadline: **2026-12-27**
- North star: `docs/NORTH-STAR.md` · Spec: `docs/specs/001-ledgerlens.md`
- Plans: `docs/plans/00-master-roadmap.md` · Closed: `01`–`07` · Next: `docs/plans/08-delivery.md`
- Evaluation: `docs/EVALUATION.md` · Testing: `docs/TESTING.md` · Security: `docs/SECURITY.md`
- Benchmarks: `docs/BENCHMARKS.md` · Evidence: `docs/evidence/p7/{VERIFICATION,SCREENSHOT-REVIEW}.md`

## P7 results at a glance
- Synthetic suite (committed generator, gitignored corpus): 150 core invoices / 10 layouts
  (45 scanned = 15 PDF +15 JPG +10 PNG +5 TIFF), 30 pairs (6 perturbed), 5 injection docs,
  5 hostile files; deterministic 0.999 exact / 99.4% table, hybrid 0.998 / 96.7%.
- Full deterministic: **555 completed / 0 unexpected failures / 5 expected hostile rejections**;
  hybrid sample: **180 completed / 0 failures** (126 live-Qwen + 54 deterministic).
  Shared-sample ablation macro exact **0.679 → 0.797**; table exact 65.6% → 71.1%
  (full-five-field line-item GT corpora only; CORD/ConfBench partial-GT excluded; synthetic
  alone 99.4% det / 96.7% hybrid).
- Validation: deterministic **64/64** det, FPR **1/72**; hybrid **27/27**, FPR **2/23**;
  paired sources counted once in detection, all pair docs excluded from clean FPR.
  Hallucination 0/52 and 0/17 explicit-null slots; injection leaks **0/5** docs.
  Reconciliation 30 pairs: P/R/F1/accuracy **1.0**.
- Search (36 queries, 185-doc synthetic corpus): keyword MRR 0.9350 / nDCG 0.9189; semantic
  0.7806 / 0.7086; hybrid 0.8840 / 0.7989; hybrid+rerank 0.9167 / 0.8774 (rerank p95 1.39 s).
- Bench: 1000-page API median **3.12 s** (2.91–3.14, 3 runs; earlier 2.86); OCR warm **2.137 p/s**
  (2.114–2.148); 200-doc batch **200/200 in 15.62 s** (12.8 docs/s; earlier fast run 5.49 s,
  host-load variance); peak RSS 634.5 MB; API docs p95 44.88 ms, search keyword/hybrid p95
  130.86 / 82.56 ms, upload ack 15.84 ms.
- Preprocess ablation (30 seeded-random scans: 10 JPG, 9 PDF, 6 PNG, 5 TIFF): line-item table
  exact **96.7% on vs 23.3% off**; 0.661 vs 0.604 s/doc — preprocessing retained.
- Public datasets are harder (CORD/SROIE/InvoiceOCR-Synth/ConfBench; GT coverage differs;
  ConfBench uses `GrossTotal`/`Advertiser`), reported honestly with concrete error analysis.

## P7 decisions (latest first; full list in `state/session-state.json`)
- 2026-12-24: Reuse existing public files + GT; never download unless missing; raw under
  gitignored `eval/data/`; InvoiceOCR-Synth JPEG bytes under `.png` uploaded via sniffed `.jpg`.
- 2026-12-24: Synthetic generator/spec/query set committed; generated 185-doc corpus gitignored
  (45 scanned = 15 PDF/15 JPG/10 PNG/5 TIFF); unique subtle page hash patterns.
- 2026-12-24: Hybrid evaluation is a pre-registered seed-42 sample (120 public: 30/corpus,
  ConfBench 10 originals × 3 variants; 60 synthetic: 30 digital + 30 scanned incl. all injection
  docs); full deterministic pass covers all 555 valid docs + 5 expected failures.
- 2026-12-24: Validation detection counts all synthetic core anomalies including paired sources
  (64/64 det, 27/27 hybrid; partner targets excluded); clean FPR excludes all paired docs
  (1/72, 2/23); hallucination only explicit-null synthetic GT (0/52, 0/17).
- 2026-12-24: Table exact ignores predicted fields absent from GT and is reported only on full
  five-field line-item GT corpora (InvoiceOCR-Synth + synthetic); partial-GT CORD/ConfBench stays
  in field-level F1 only. Report drift guard `--check-report`; charts Pillow PNGs; observer PASS.
- 2026-12-24: P7 fixes: OCR daemon fallback, LLM `allow_join_result()`, injection line redaction,
  tabular synonyms, mixed-type line-item sort; panel round-2 fixes GT-aware table exact,
  paired-source validation scope, 5 TIFF scans + query sync, env-token CLI/non-zero failures/seed/
  relative path, `test_eval_harness.py`.
- 2026-12-24: Review panel R1/R2/R3 + Q1/Q2/Q3 all APPROVED; zero unresolved blockers.
- 2026-12-23 (P6): see prior close decisions in state (`auth`, `rate limits`, `reliability`,
  `observability`, `bench`, 6-command gate PASS, panel approved).

## In progress
- None — P7 closed; compose stack down; llama-server stopped; no remote configured.

## Next (in order)
1. **P8 delivery** (`docs/plans/08-delivery.md`) in a fresh session: README, architecture + DB
   schema docs, EVAL/BENCHMARKS reports already exist, AI disclosure/prompts, walkthrough script +
   recording, public GitHub repo `ibraramin/ledgerlens` + Pages demo, CI workflow, final panels,
   submission checklist. Pending founder confirmations unchanged (north-star draft, repo name,
   walkthrough method, optional hosted backend).
2. Keep public datasets/models out of git; commit per task; deadline 2026-12-27.

## Blockers / holds
- None blocking. Holds: no GitHub push before P8; never commit datasets/secrets/models
  (`eval/data`, `deploy/.env`, models gitignored); one plan per session; compose stack down.
- P7 residuals: public extraction accuracy still low (CORD/SROIE/InvoiceOCR-Synth/ConfBench);
  hybrid clean-doc FPR 2/23 (OCR noise); search rerank p95 ~1.39 s (CPU cross-encoder, default
  off); injection redaction is a heuristic line filter (paraphrases rely on fencing/evidence
  gate); hybrid sample is 180 docs; evaluation covers record 0 only; preprocess ablation n=30
  synthetic scans; benchmark batch/OCR spread varies with host load (documented across runs).
- P6/P4/P5 residuals remain as recorded in `state/session-state.json`.
