# LedgerLens evaluation summary

<!-- EVAL_RESULTS_START -->
*Report generated: 2026-12-23T22:58:46.641212+00:00 · seed 42 · commit `83d548e`*

| Run | Docs evaluated | Expected failures | Unexpected failures | Macro field F1 | Macro exact acc | Table exact | Validation det/FPR | Hallucination rate | Reconciliation F1 |
|---|---:|---:|---:|---:|---:|---:|---|---|---|
| deterministic | 555 | 5 | 0 | 0.766 | 0.667 | 39.9% | 100.0% / 1.4% | 0.0% | 1.000 |
| hybrid | 180 | 0 | 0 | 0.859 | 0.797 | 43.5% | 100.0% / 8.7% | 0.0% | — |

### Per-corpus accuracy

| Run | Corpus | Docs | Macro exact | Macro F1 | Table exact | Validation det/FPR |
|---|---|---:|---:|---:|---:|---|
| deterministic | confbench | 75 | 0.093 | 0.117 | 0.0% | — |
| deterministic | cord | 100 | 0.092 | 0.155 | 0.0% | — |
| deterministic | sroie | 100 | 0.203 | 0.215 | 0.0% | — |
| deterministic | synth | 100 | 0.385 | 0.452 | 0.0% | — |
| deterministic | synthetic | 180 | 0.999 | 0.999 | 99.4% | 100.0% / 1.4% |
| hybrid | confbench | 30 | 0.150 | 0.200 | 0.0% | — |
| hybrid | cord | 30 | 0.325 | 0.455 | 0.0% | — |
| hybrid | sroie | 30 | 0.621 | 0.701 | 0.0% | — |
| hybrid | synth | 30 | 0.677 | 0.759 | 20.0% | — |
| hybrid | synthetic | 60 | 0.998 | 0.998 | 96.7% | 100.0% / 8.7% |

### Ablation on the shared 180-doc hybrid sample

| Run on shared sample | Macro exact | Macro F1 | Table exact |
|---|---:|---:|---:|
| deterministic | 0.679 | 0.776 | 40.1% |
| hybrid | 0.797 | 0.859 | 43.5% |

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

Table exact match: deterministic 39.9%, hybrid 43.5%.

### Validation, reliability, and search

| Check | Value |
|---|---|
| deterministic validation detection | 48 / 48 (100.0%) |
| deterministic validation false positives | 1 / 72 clean docs (1.4%) |
| deterministic explicit-null hallucination | 0 / 52 slots (0.0%) |
| deterministic injection leakage | 0 leaks across 5 docs |
| deterministic reconciliation | P 100.0% / R 100.0% / F1 1.000 / acc 100.0% (n=30) |
| hybrid validation detection | 14 / 14 (100.0%) |
| hybrid validation false positives | 2 / 23 clean docs (8.7%) |
| hybrid explicit-null hallucination | 0 / 17 slots (0.0%) |
| hybrid injection leakage | 0 leaks across 5 docs |
| Search keyword | MRR 0.9398 · nDCG@10 0.9503 · p95 wall 30.60 ms |
| Search semantic | MRR 0.7806 · nDCG@10 0.7086 · p95 wall 35.31 ms |
| Search hybrid | MRR 0.8715 · nDCG@10 0.8042 · p95 wall 59.70 ms |
| Search hybrid_rerank | MRR 0.9167 · nDCG@10 0.8747 · p95 wall 1412.01 ms |
<!-- EVAL_RESULTS_END -->
