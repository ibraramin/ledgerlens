# Active Context (rolling memory)

## Current task
**P7 evaluation corpus/harness/reports/benchmarks DONE (2026-12-24).** Final gate **PASS 4/4**
(`/var/tmp/opencode/gates/gate-20261224-045455.log`): ruff/mypy clean, **311 backend tests**;
`eval.sh --suite smoke` OK; `bench.sh` BENCH OK (`eval/reports/perf-20261224-045711.json` →
`docs/BENCHMARKS.md`); eval docs `--check-report` OK. Full report:
`eval/reports/eval-latest.json` / `eval/reports/eval-20261224-020420/report.json`
(`git_commit: 83d548e`) → `docs/EVALUATION.md`. **Next: P8 delivery.**

## Project
- Repo: `/home/shafin/projects/ledgerlens` (main, no remote) · Deadline: **2026-12-27**
- North star: `docs/NORTH-STAR.md` · Spec: `docs/specs/001-ledgerlens.md`
- Plans: `docs/plans/00-master-roadmap.md` · Closed: `01`–`07` · Next: `docs/plans/08-delivery.md`
- Evaluation: `docs/EVALUATION.md` · Testing: `docs/TESTING.md` · Security: `docs/SECURITY.md`
- Benchmarks: `docs/BENCHMARKS.md` · Evidence: `docs/evidence/p7/{VERIFICATION,SCREENSHOT-REVIEW}.md`

## P7 results at a glance
- Synthetic suite (committed generator, gitignored corpus): 150 core invoices / 10 layouts,
  30 pairs (6 perturbed), 5 injection docs, 5 hostile files; deterministic 0.999 exact / 99.4%
  table, hybrid 0.998 / 96.7%.
- Full deterministic: **555 completed / 0 unexpected failures / 5 expected hostile rejections**;
  hybrid sample: **180 completed / 0 failures** (126 live-Qwen + 54 deterministic).
  Shared-sample ablation macro exact **0.679 → 0.797**; table exact 40.1% → 43.5%.
- Validation: deterministic **48/48** det, FPR **1/72**; hybrid **14/14**, FPR **2/23**.
  Hallucination 0/52 and 0/17 explicit-null slots; injection leaks **0/5** docs.
  Reconciliation 30 pairs: P/R/F1/accuracy **1.0**.
- Search (36 queries): keyword MRR 0.9398 / nDCG 0.9503; semantic 0.7806 / 0.7086;
  hybrid 0.8715 / 0.8042; hybrid+rerank 0.9167 / 0.8747 (rerank CPU p95 1.41 s).
- Bench: 1000-page API median **2.86 s** (2.63–2.87, 3 runs); OCR warm **2.12 p/s** (median 3,
  2.086–2.129); 200-doc batch **200/200 in 6.94 s** (28.83 docs/s); peak RSS 636 MB;
  API docs p95 47.89 ms, search keyword/hybrid p95 66.78 / 72.16 ms, upload ack 17.04 ms.
- Preprocess ablation (30 scanned): line-item table exact **96.7% on vs 33.3% off**;
  0.749 vs 0.697 s/doc — preprocessing retained.
- Public datasets are harder (CORD/SROIE/InvoiceOCR-Synth/ConfBench; GT coverage differs;
  ConfBench uses `GrossTotal`/`Advertiser`), reported honestly with concrete error analysis.

## P7 decisions (latest first; full list in `state/session-state.json`)
- 2026-12-24: Reuse existing public files + GT; never download unless missing; raw under
  gitignored `eval/data/`; InvoiceOCR-Synth JPEG bytes under `.png` uploaded via sniffed `.jpg`.
- 2026-12-24: Synthetic generator/spec/query set committed; generated 185-doc corpus gitignored;
  unique subtle page hash patterns avoid accidental near-duplicate advisories.
- 2026-12-24: Hybrid evaluation is a pre-registered seed-42 sample (120 public: 30/corpus,
  ConfBench 10 originals × 3 variants; 60 synthetic: 30 digital + 30 scanned incl. all injection
  docs); full deterministic pass covers all 555 valid docs + 5 expected failures.
- 2026-12-24: Clean validation FPR measured on synthetic non-pair clean docs only; paired docs
  excluded (intentional duplicate keys/perturbations); hallucination only on explicit-null GT.
- 2026-12-24: Report drift guard `--check-report` renders the results block from committed
  `eval-latest.json`; charts via Pillow PNGs; observer PASS after label/zero-bar fixes.
- 2026-12-24: P7 fixes: OCR daemon fallback (no process pool in Celery prefork children),
  `allow_join_result()` for real LLM queue wait, line-level injection redaction before prompting,
  tabular synonyms, mixed-type line-item sort key.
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
  hybrid clean-doc FPR 2/23 (OCR noise); search rerank p95 ~1.4 s (CPU cross-encoder, default off);
  injection redaction is a heuristic line filter, not a formal guarantee; hybrid sample is
  180 docs; evaluation covers record 0 only; preprocess ablation n=30 synthetic scans.
- P6/P4/P5 residuals remain as recorded in `state/session-state.json`.
