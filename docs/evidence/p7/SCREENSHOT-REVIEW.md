# Plan 7 Chart / Visual Review

Reviewer: `@observer` (vision) · session `ses_d5ae7224effew5OSwP3EVEbbFH` · 2026-12-24

Artifacts reviewed (all under `docs/assets/eval/`):

- `field_f1.png` — scalar field F1, deterministic vs hybrid
- `accuracy_by_subset.png` — macro scalar exact accuracy by corpus
- `validation_reliability.png` — validation detection/FPR, hallucination, injection leak, reconciliation F1
- `search_quality.png` — MRR / nDCG@10 by search mode

## Round 1 — FAIL (fixable)

- High-value bar labels (`0.99`/`1.00`) printed inside dark bar tops and overlapped gridlines.
- Zero bars (`Hallucination`, `Injection leak`) looked absent rather than zero.
- Corpus labels `synth` (public dataset) vs `synthetic` (suite) were confusingly similar; reliability
  labels (`val det`, `hal det`, `inj leak`) were unexplained.

## Fixes applied

- More top margin; value labels moved above bar tops; zero values get a visible 2px baseline marker
  with explicit `0.00` label.
- Corpus display names: `CORD-v2`, `SROIE`, `InvoiceOCR-Synth`, `ConfBench`, `Synthetic suite`.
- Reliability labels spelled out: `Validation detection`, `False-positive rate`, `Hallucination`,
  `Injection leak`, `Reconciliation F1`.

## Round 2 — PASS

- `field_f1.png`: all labels clear above bars; no clipping/overlap.
- `accuracy_by_subset.png`: expanded labels fit; `1.00` labels legible above bars.
- `validation_reliability.png`: spelled-out labels fit; zero markers visible for Hallucination and
  Injection leak.
- `search_quality.png`: clean; MRR/nDCG@10 legend and labels legible.
- Minor: `Validation FPR` acronym → renamed to `False-positive rate`; final confirmation **PASS**
  (all 4 charts clean, no overlap/clipping).
