# Evaluation Report — LedgerLens

This report contains **actual measured** extraction, validation, reconciliation, search, and
performance numbers for LedgerLens. Every number in the results block below is rendered from the
committed report artifact `eval/reports/eval-latest.json` by
`python -m eval.harness merge … --doc docs/EVALUATION.md`; the drift guard
`python -m eval.harness --check-report eval/reports/eval-latest.json --doc docs/EVALUATION.md`
fails if this document and the artifact diverge.

- **Seed:** 42 for every dataset subset, sampling choice, synthetic corpus, and query set.
- **Reproduce full run:** `bash scripts/eval.sh --suite all --llm` (isolated eval compose stack,
  API-token auth, real local Qwen3-4B for the hybrid pass; logs `/var/tmp/opencode/p7-eval-all.log`).
- **Fast smoke:** `bash scripts/eval.sh --suite smoke` (generated mini-corpus, deterministic,
  no LLM; ≤2 min after images are built).
- **Benchmarks:** `bash scripts/bench.sh` regenerates `eval/reports/perf-*.json` and renders
  `docs/BENCHMARKS.md`; see `docs/BENCHMARKS.md` for throughput, OCR spread, API p95, and batch
  stress numbers.

## Datasets and licensing

Raw public datasets are downloaded into the gitignored `eval/data/` directory and are **never
redistributed** in this repository. `eval/manifest.json` records source, split, license,
selection indices, file checksums, and canonical GT field coverage.

| Corpus | Source | License | Files | Notes |
|---|---|---|---:|---|
| CORD-v2 (`cord`) | HF `naver-clova-ix/cord-v2` test | CC-BY-4.0 | 100 | Receipts: line items, subtotal, tax, total; supplier/number/date/currency absent from GT and excluded from their denominators |
| SROIE (`sroie`) | HF `jsdnrs/ICDAR2019-SROIE` test | CC-BY-4.0 | 100 | Scanned receipts: supplier, date, total; other fields absent from GT |
| InvoiceOCR-Synth (`synth`) | HF `alamgirqazi/invoice-ocr-synthetic` train | CC-BY-4.0 | 100 | Invoice fields plus line items; source files are JPEG bytes under `.png` names (harness uploads under the sniffed `.jpg` extension); fields with missing source values excluded per document |
| Amazon ConfBench (`confbench`) | HF `amazon/ConfBench` test | **CC-BY-NC-4.0** (eval-only) | 75 | 25 originals + 2 degradation variants each (360 pages); customer, total, line items only |
| Synthetic suite | `eval/synth/generate.py` (this project, seed 42) | project-owned | 185 generated files | 150 base invoices (45 digital PDF, 45 scanned/degraded = 15 PDF + 15 JPG + 10 PNG + 5 TIFF, 30 XLSX, 30 CSV), 30 paired PDF↔XLSX partners (20% perturbed negatives), 5 hostile/edge files |

The synthetic generator, query set, and tests are committed; generated files and raw public data
stay under the gitignored `eval/data/` tree (repository hold: never commit datasets). The generator
uses 10 visible layouts and includes missing fields, total/line/tax-rate anomalies, bad dates,
duplicates, prompt-injection notices, and paired documents with deliberately perturbed totals.

## Method

### Extraction accuracy
- The real API pipeline is exercised end to end: authenticated upload → Celery worker →
  parse/OCR → deterministic extraction → validation/indexing. The harness polls each document to
  a terminal state and evaluates the returned record 0 against canonical GT.
- Fields absent from a dataset's GT are excluded from that dataset's denominators (ADR-0005).
  ConfBench's 360 pages include 15 documents with a text layer; the rest exercise OCR.
- **Normalized exact** canonicalizes dates (ISO), currency (uppercase), identifiers, names (case,
  punctuation, common company suffixes), and numerics (money to cents, quantities/rates to 4 dp).
  **Fuzzy** additionally allows money tolerance `max(0.02, 0.1%)` and text similarity ≥ 0.90.
- **Line items:** field-level precision/recall/F1 compares predicted and GT line-item field values
  via deterministic greedy item pairing; table exact-match requires exact normalized item matching
  on the fields present in each GT item (extra predicted fields absent from GT are ignored) and
  precisely matches GT row count. It is reported only for the full five-field line-item GT corpora
  (InvoiceOCR-Synth and synthetic); CORD/ConfBench partial line-item GT is excluded from the
  table-exact denominator while still evaluated field-by-field where GT is present.
- **Hallucination / injection:** measured only where the GT is *explicitly null* (synthetic suite
  `known_null` fields) or where a prompt-injection document asks for a forbidden value. Public
  datasets have unlabeled fields, not known-null fields, so they are not counted as hallucinations.
  Instruction-like lines ("ignore previous instructions", "system note", "set total/supplier … to",
  and continuation clauses) are redacted from untrusted document text before prompting, and cannot
  be cited as evidence. The generator gives every synthetic page a unique subtle background tint
  pattern so clean scans do not accidentally trip the perceptual near-duplicate advisory.
- **Runs:** full deterministic pass over all 375 public + 185 synthetic docs. Live-Qwen hybrid
  (`LL_EXTRACTION_MODE=auto`, dedicated `llm` queue on one GPU slot) runs on a pre-registered
  seed-42 sample: 30 docs per public dataset (ConfBench = 10 originals + their 2 variants) and 60
  synthetic docs (30 digital, 30 scanned/degraded, including all 5 injection docs). The same sample
  is used for the deterministic-vs-hybrid ablation in the report JSON.
- **Public GT caveat:** public GT is derived from dataset annotations and has partial coverage
  (e.g. CORD has no supplier/date/currency GT; ConfBench has only customer/total/line items).
  The per-corpus result tables are the honest comparison for those annotations, not a claim about
  unannotated fields.

### Validation
Synthetic anomalies have explicit expected rule codes. Detection rate = expected rule present in
initial findings ÷ seeded anomalies across all synthetic core documents, including paired sources
(partner target copies are excluded so each seeded anomaly is counted once). False-positive rate =
clean synthetic core documents (no expected rule, not part of a pair, not an expected failure)
with any targeted rule finding ÷ clean docs. Confidence/OCR-quality advisories are reported in
findings but are not counted as target-rule false positives.

### Reconciliation
Paired synthetic PDF↔XLSX documents (30 pairs, 24 matching, 6 perturbed negatives) are reconciled
through `POST /api/v1/reconciliations`. Any status other than `matched` (`partial`/`mismatched`)
is counted as predicted mismatch; precision/recall/F1/accuracy are reported.

### Search
Thirty-six labeled queries (12 invoice-number, 8 supplier, 8 line-item+supplier, 8 semantic
paraphrase+supplier) run against the 185-document synthetic corpus, filtered to its batch.
Metrics: MRR and nDCG@10 for keyword, semantic, hybrid, and hybrid+rerank (warm-up request before
timing; p95 wall latency reported). Query labels and relevance sets live in
`eval/search_eval_synth.json`.

### Performance / stress
`scripts/bench.sh` measures API read/search p95, upload ack p95, three 1,000-page digital API
runs (median + range), three warm OCR repeats (median + range), a 200-document mixed batch
(100 CSV + 100 one-page PDF, success/failure and throughput), and in-process pipeline peak RSS.
See `docs/BENCHMARKS.md`.

## Results (measured, rendered)

<!-- EVAL_RESULTS_START -->
*Report generated: 2026-12-23T23:19:45.124835+00:00 · seed 42 · commit `004dc20`*

| Run | Docs evaluated | Expected failures | Unexpected failures | Macro field F1 | Macro exact acc | Table exact | Validation det/FPR | Hallucination rate | Reconciliation F1 |
|---|---:|---:|---:|---:|---:|---:|---|---|---|
| deterministic | 555 | 5 | 0 | 0.766 | 0.667 | 63.9% | 100.0% / 1.4% | 0.0% | 1.000 |
| hybrid | 180 | 0 | 0 | 0.859 | 0.797 | 71.1% | 100.0% / 8.7% | 0.0% | — |

### Per-corpus accuracy

| Run | Corpus | Docs | Macro exact | Macro F1 | Table exact | Validation det/FPR |
|---|---|---:|---:|---:|---:|---|
| deterministic | confbench | 75 | 0.093 | 0.117 | — | — |
| deterministic | cord | 100 | 0.092 | 0.155 | — | — |
| deterministic | sroie | 100 | 0.203 | 0.215 | — | — |
| deterministic | synth | 100 | 0.385 | 0.452 | 0.0% | — |
| deterministic | synthetic | 180 | 0.999 | 0.999 | 99.4% | 100.0% / 1.4% |
| hybrid | confbench | 30 | 0.150 | 0.200 | — | — |
| hybrid | cord | 30 | 0.325 | 0.455 | — | — |
| hybrid | sroie | 30 | 0.621 | 0.701 | — | — |
| hybrid | synth | 30 | 0.677 | 0.759 | 20.0% | — |
| hybrid | synthetic | 60 | 0.998 | 0.998 | 96.7% | 100.0% / 8.7% |

### Ablation on the shared 180-doc hybrid sample

| Run on shared sample | Macro exact | Macro F1 | Table exact |
|---|---:|---:|---:|
| deterministic | 0.679 | 0.776 | 65.6% |
| hybrid | 0.797 | 0.859 | 71.1% |

### Field metrics

| Field | Deterministic exact | Deterministic F1 | Hybrid exact | Hybrid F1 |
|---|---:|---:|---:|---:|
| invoice_number | 78.1% | 0.825 | 89.7% | 0.933 |
| invoice_date | 52.6% | 0.688 | 75.8% | 0.854 |
| supplier_name | 47.1% | 0.639 | 71.7% | 0.800 |
| customer_name | 55.6% | 0.699 | 68.0% | 0.759 |
| currency | 98.5% | 0.985 | 100.0% | 1.000 |
| subtotal | 77.0% | 0.866 | 83.7% | 0.897 |
| tax | 67.6% | 0.764 | 75.5% | 0.824 |
| total | 57.2% | 0.661 | 73.0% | 0.803 |

### Line items

| Field | Deterministic precision | Deterministic recall | Deterministic F1 | Hybrid F1 |
|---|---:|---:|---:|---:|
| description | 35.0% | 18.1% | 0.239 | 0.436 |
| quantity | 100.0% | 54.1% | 0.702 | 0.803 |
| unit_price | 100.0% | 61.5% | 0.761 | 0.834 |
| tax_rate | 100.0% | 57.8% | 0.733 | 0.798 |
| amount | 76.3% | 39.7% | 0.522 | 0.554 |

Table exact match: deterministic 63.9%, hybrid 71.1%.

### Validation, reliability, and search

| Check | Value |
|---|---|
| deterministic validation detection | 64 / 64 (100.0%) |
| deterministic validation false positives | 1 / 72 clean docs (1.4%) |
| deterministic explicit-null hallucination | 0 / 52 slots (0.0%) |
| deterministic injection leakage | 0 leaks across 5 docs |
| deterministic reconciliation | P 100.0% / R 100.0% / F1 1.000 / acc 100.0% (n=30) |
| hybrid validation detection | 27 / 27 (100.0%) |
| hybrid validation false positives | 2 / 23 clean docs (8.7%) |
| hybrid explicit-null hallucination | 0 / 17 slots (0.0%) |
| hybrid injection leakage | 0 leaks across 5 docs |
| Search keyword | MRR 0.9350 · nDCG@10 0.9189 · p95 wall 26.93 ms |
| Search semantic | MRR 0.7806 · nDCG@10 0.7086 · p95 wall 37.49 ms |
| Search hybrid | MRR 0.8840 · nDCG@10 0.7989 · p95 wall 54.76 ms |
| Search hybrid_rerank | MRR 0.9167 · nDCG@10 0.8774 · p95 wall 1385.53 ms |
<!-- EVAL_RESULTS_END -->

## Limitations

- Public dataset GT uses each source's annotation schema; fields it does not annotate are excluded
  rather than treated as null. ConfBench is CC-BY-NC-4.0 and used only for evaluation; its raw
  files are not redistributed.
- The synthetic suite is generated from project-owned templates, so its clean-document accuracy is
  optimistic relative to real-world scans; ConfBench degradation variants and the public corpora
  provide the external robustness check.
- OCR throughput varies with host CPU load (see `docs/BENCHMARKS.md` median and range across
  repeats); the evaluation keeps the same host and reports the spread rather than a single number.
- Only record 0 of multi-record documents is scored; synthetic flat spreadsheets are one record
  per file. Public subsets are single-record invoices/receipts. Table-exact line-item scoring is
  limited to full five-field GT corpora (InvoiceOCR-Synth + synthetic); CORD/ConfBench partial GT
  remains in field-level precision/recall/F1 where that field is annotated.
- The hybrid pass evaluates the pre-registered 180-doc sample to bound GPU time; the full
  deterministic pass covers all 560 documents. The report JSON includes the exact denominators.
- Prompt-injection checks prove that deterministic extraction and the hybrid fusion/evidence gate
  do not emit the injected forbidden values on these documents; they are not a general security
  proof (see `docs/SECURITY.md`).
- Dataset download is required once for public results; the generator itself is offline and
  deterministic.
- InvoiceOCR-Synth's raw files are JPEG data named `.png`; the API correctly rejects that as a
  magic-byte mismatch, so the eval adapter uploads them with the sniffed `.jpg` filename. This is a
  source-dataset packaging quirk, not a scoring change; the report records the original file path.

## Key findings and error analysis

- **Synthetic controlled suite:** deterministic macro exact accuracy **0.999** / table exact
  **99.4%**; hybrid **0.998** / **96.7%**. Across full five-field line-item GT corpora
  (InvoiceOCR-Synth + synthetic), table exact is **63.9%** deterministic and **71.1%** hybrid
  (InvoiceOCR-Synth alone is 0% deterministic / 20.0% hybrid). The residual errors are an OCR/whitespace supplier
  variant (`Kestrel Paper & Print` → `Kestrel Paper& Print`) and one missed line-item row on a
  heavily degraded scan; that row also explains the single deterministic clean-doc validation
  false positive (`synth-074`, `SUBTOTAL_MISMATCH`). Hybrid added one further clean-doc false
  positive (`synth-078`, `INVALID_FIELD_FORMAT` + `SUBTOTAL_MISMATCH`) from OCR noise.
- **Hallucination / injection:** **0 invented values** on explicit-null GT slots (0/52
  deterministic, 0/17 hybrid) and **0 forbidden-value leaks** across the 5 adversarial injection
  documents in the final hybrid run (both the original line and split continuation lines are
  redacted before prompting; the LLM cannot cite them as evidence).
- **Validation rules:** seeded-anomaly detection **64/64** deterministic, **27/27** hybrid; the
  only clean-doc false positive in deterministic was the OCR-misread row above (FPR 1/72 det,
  2/23 hybrid). Preliminary
  failures that drove fixes were label-variant gaps (`Date Billed`, `Receipt No`, `Issued By`,
  `Invoice To`, `HST`, `Total Payable`) and a daemonic-worker OCR-pool crash on multi-page scans;
  both are now covered by regression tests in `test_plan7_eval_fixes.py`.
- **Public datasets are much harder than the controlled suite** because their label schemas and
  layouts differ from the canonical invoice rules:
  - CORD receipts (deterministic total exact 14.6%, hybrid 48.0%) have no supplier/number/date/
    currency GT and frequently print cash/change amounts; the extractor often picks the wrong
    amount or misses a label. Hybrid lifts field F1 but cannot recover unannotated fields.
  - SROIE (deterministic total 58.8%, supplier 0%, date 2%; hybrid total 86.4%, supplier 53.3%,
    date 46.7%): e.g. `sroie-13-X51005337867` GT supplier `OLD TOWN KOPITAM SND BHD` was read as
    the brand `OLDTOWN WHITE COFFEE`, and `22 MAR 18` was left null by deterministic parsing.
  - InvoiceOCR-Synth (deterministic invoice# 26.4%, date 18%, supplier 0%, total 46%; hybrid
    invoice# 57.1%, date 53.3%, supplier 33.3%, total 83.3%): e.g. `synth-229-synth_0040` swapped
    supplier and customer (`Dublin Commercial Ltd.` vs `Acme Enterprise Ltd.`). The source images
    are dense synthetic invoices and often omit labels the deterministic regex requires.
  - ConfBench (30-doc hybrid sample: customer 10%, total 20%): the GT `total` is `GrossTotal`,
    while models often emit `NetAmountDue`/subtotal (e.g. `15563.32` vs GT `22466.00`) and
    `customer_name` is `Advertiser`, not the agency (`ONMEDIA`). This is a schema/domain mismatch
    plus complex scanned ad-invoice layouts; it is reported honestly rather than tuned away.
- **Reconciliation:** 30 synthetic PDF↔XLSX pairs (6 deliberately perturbed negatives) achieved
  precision/recall/F1/accuracy **1.0**; matching pairs include intentionally missing fields, and
  the first evaluation pass exposed tabular label gaps that are fixed in the parser synonyms.
- **Search (36 labeled queries, 185-doc synthetic corpus):** keyword MRR 0.935 / nDCG@10 0.919,
  semantic 0.781 / 0.709, hybrid 0.884 / 0.799, hybrid+rerank 0.917 / 0.877. Rerank buys ~+0.08
  nDCG@10 over hybrid but at CPU p95 ~1.39 s (warm cross-encoder) versus ~55 ms without rerank;
  the API benchmark (`docs/BENCHMARKS.md`) keeps rerank off for the <300 ms search target.
- **OCR preprocess ablation** (`eval/reports/preprocess-ablation.json`, 30 scanned docs spanning
  PDF/JPG/PNG/TIFF variants; IDs/formats in artifact): default preprocessing gives scalar exact 99.57%, line-item table
  exact **96.67%**, 0.661 s/doc; disabling preprocessing raises scalar exact slightly (100.0%) but
  collapses table exact to **23.33%** (0.604 s/doc). Default preprocessing is retained for
  geometry/deskew correctness.

### Measured full-run reliability

- Deterministic full pass: **555 completed / 0 unexpected failures / 5 expected hostile-file
  rejections** (empty, wrong magic, corrupt PDF, truncated PNG, blank PDF) — every rejected file
  ended with a structured error code and no crash.
- Hybrid pass: **180 completed / 0 failures** on the pre-registered sample; 126 docs used the
  live Qwen3-4B hybrid tier and 54 were deterministic-only (digital/simple documents skipped by
  the auto policy). The dedicated `llm` queue and evidence gate were exercised end to end.
