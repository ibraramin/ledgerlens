# ADR-0005 — Evaluation datasets & licensing

**Status:** accepted (2026-12-22) · **Owner:** orchestrator

## Context
Brief Task 7: evaluate on a labeled dataset and report actual extraction accuracy, processing
time, success/failure rate. No labeled data provided; must use public datasets with variable
complexity. Verified via HF APIs (Dec 2026).

## Decision
| Corpus | Source (no-auth) | Use | License / handling |
|---|---|---|---|
| CORD-v2 test (streaming subset) | HF `naver-clova-ix/cord-v2` | Receipts: line items, subtotal/tax/total | CC-BY-4.0; not redistributed |
| SROIE | HF `jsdnrs/ICDAR2019-SROIE` | Scanned receipts: supplier/date/total | CC-BY-4.0; not redistributed |
| InvoiceOCR-Synth (subset) | HF `alamgirqazi/invoice-ocr-synthetic` | Invoice #, customer, currency, line items | CC-BY-4.0; not redistributed |
| Amazon ConfBench (subset) | HF `amazon/ConfBench` (`pdfs/...__original.pdf` + 2 degradations) | Degraded-scan robustness | CC-BY-NC-4.0 → **eval only**, never redistributed, noted in EVALUATION.md |
| Synthetic suite (ours) | `eval/synth/` generator, seed 42 | Full-schema GT incl. PDF↔XLSX/CSV pairs, anomalies, injection, corrupt, degraded, 1,000-page stress | project-owned; committed |

- GT adapters normalize each dataset to canonical fields; **fields absent from a dataset's GT are
  excluded from that dataset's denominators** (stated per report table).
- DocILE skipped (download token-gated); FUNSD/Kleister skipped (no invoice fields/line items);
  VRDU unverified.
- No public paired PDF+XLSX invoice corpus exists → synthetic paired generator with ~20 % perturbed
  negatives is the reconciliation benchmark.
- `eval/datasets/build.py` downloads only fixed subsets with checksums/manifest; `eval/manifest.json`
  records source, license, split, seed; raw data gitignored (`eval/data/`).

## Consequences / risks
- Streaming APIs need re-verification at download time (P2 kickoff, P7); any dataset that fails
  gets swapped for another subset and documented; synthetic suite guarantees full coverage regardless.
- Streaming-subset quality unknown until P2/P3 → adapters + `inspect` step validate GT fields early.
