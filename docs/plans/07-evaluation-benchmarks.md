# Plan 7 — Evaluation corpus, harness, metrics, benchmarks

- **Owner:** orchestrator · **Status:** draft (refine at session start) · **Est:** 7–8 h
- **North-star link:** brief Task 7 + deliverable 7 — automated tests of processing/OCR/spreadsheet/
  AI/validation/API/failures; evaluation on a labeled dataset with **actual measured** accuracy,
  processing time, success rate, failure rate.
- **Spec refs:** §12 testing, §13 evaluation methodology, ADR-0005, NORTH-STAR success metrics.

## Scope
- Dataset builder: `eval/datasets/build.py` (verify downloads, checksums, manifest with license,
  split, seed; subsets sized for time: e.g. CORD-v2 test 100–150, SROIE 100, InvoiceOCR-Synth 100,
  ConfBench original+2 degr. × 25); `inspect` step prints GT field coverage. GT adapters →
  canonical schema (`eval/datasets/adapters/{cord,sroie,synth,confbench}.py`); absent fields excluded.
- Synthetic suite `eval/synth/`: ≥150 invoice GT records, ≥10 layouts; render digital PDF (ReportLab),
  scanned/degraded (render→augment: rotate/skew/blur/noise/JPEG/low-DPI/shadow/crop), images
  (PNG/JPEG/TIFF), XLSX (multi-sheet key-value+table, flat), CSV; anomalies: missing fields,
  arithmetic errors, tax-rate errors, dupes (newline/near), bad dates/currency; injection docs;
  corrupt/edge files; **PDF↔XLSX / PDF↔CSV paired sets with 20 % perturbed negatives**; 1,000-page
  PDF generator (digital + scanned-page slice). Deterministic seed.
- Eval harness `eval/harness.py`: runs the real pipeline (in-process eager or against API) over a
  corpus; computes: per-field normalized-exact accuracy + fuzzy accuracy + P/R/F1 (GT-present);
  line-item field F1 + table exact match; hallucination rate (non-null vs GT-null); doc success/
  failure by error class; validation detection rate/FP rate/F1; reconciliation P/R/F1; per-stage
  timing p50/p95; throughput; option ablations (deterministic-only vs hybrid, OCR preprocess on/off,
  degradation level); writes `eval/reports/<ts>/report.json` + summary markdown + matplotlib charts.
- Search eval: labeled query set (30+ queries on synthetic corpus, relevance judgments) → MRR/nDCG@10
  keyword vs semantic vs hybrid (+rerank).
- Reports: `docs/EVALUATION.md` (method, datasets/licenses/limitations, tables with real numbers,
  charts, error analysis with examples, hallucination findings), `docs/BENCHMARKS.md` (1000-page
  wall time, OCR pages/s, API p95, memory, hardware/env), `docs/TESTING.md` (test inventory, coverage,
  how to run, CI artifact links).
- CI: eval smoke (≤2 min subset) job; full report command documented.

## DoD
`task-gate.sh`: `pytest -q` (all suites incl. eval unit tests on mini fixtures); `uv run python -m
eval.harness --suite smoke` exits 0 and writes summary; full `--suite all` run produces
`eval/reports/<ts>/report.json`; reports + charts committed. Exit 0.

## Acceptance
- Reports contain real measured numbers (no placeholders), reproducible with seed 42 + command.
- All metrics in NORTH-STAR table measured: accuracy/F1, hallucination (0), validation det/FP,
  1000-page time, OCR pages/s, API p95, success/failure rates.
- Every public dataset used is listed with license and not redistributed; synthetic suite committed.
- Failure/error analysis written with concrete examples.
