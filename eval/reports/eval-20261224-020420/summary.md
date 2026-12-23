# LedgerLens evaluation summary

<!-- EVAL_RESULTS_START -->
*Report generated: 2026-12-23T23:10:34.772381+00:00 · seed 42 · commit `7f64f73`*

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
