# P2 verification evidence (ingestion & parsing)

- **Commits:** see `git log --oneline -8` — `d8ffd6b` (P2 implementation), `dc234af` + round-2
  fix (review fixes), docs/evidence commits
- **Date:** 2026-12-22 · **Hardware:** 16 vCPU, 14 GB RAM, RTX 3050 Laptop (4 GB) · Python 3.12.14
- **Plan:** `docs/plans/02-ingestion-parsing.md` · **Spec:** FR-1.1 … FR-1.8, §11, §14

## DoD gate (three commands, all exit 0)

Command: `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/smoke_formats.sh" "cd apps/api && uv run python ../../eval/datasets/build.py --subset all --inspect"`
Log: `/var/tmp/opencode/gates/gate-20261222-202718.log` → **GATE PASSED (3/3)**
(earlier runs: `gate-20261222-202131.log` after the first fixes, `gate-20261222-200636.log` before review)

| Step | Command | Observed |
|---|---|---|
| 1 | `bash scripts/api_checks.sh` (starts db+redis, checks, stops) | ruff: All checks passed; mypy: Success, no issues in 29 files; pytest: **93 passed** in 18.8 s |
| 2 | `bash scripts/smoke_formats.sh` (clean volume `down -v` → `up --build --wait` → checks → `down`) | hostile corpus 11/11 structured failures; API boundary 415/415/422 checks; 11 valid format uploads asserted; duplicate returns existing doc; health/ready green → `SMOKE-FORMATS OK` |
| 3 | `cd apps/api && uv run python ../../eval/datasets/build.py --subset all --inspect` | exit 0; files ready 100/100/100/75 (reused by sha256); manifest `eval/manifest.json` (4 subsets, 375 files, 135.3 MB); coverage tables printed |

Repro: from repo root; compose stack is left **down** after the gate.

## Benchmarks (`scripts/bench_ingest.py`, 16-core CPU host)

Command: `cd apps/api && uv run python ../../scripts/bench_ingest.py` (OCR 8-page batch of the degraded
`scanned_invoice.png`, no cache; 1,000-page digital PDF built by repeating `sample_invoice.pdf`).
Log: `/var/tmp/opencode/p2-bench.log`.

| Metric | Observed (latest run) | Earlier run |
|---|---|---|
| OCR 8 pages, cold persistent pool (4 workers × 2 threads) | 5.278 s → **1.516 pages/s** | 5.145 s → 1.555 pages/s |
| OCR 8 pages, warm pool (same batch) | 4.027 s → **1.987 pages/s** | 3.995 s → 2.002 pages/s |
| 1,000-page digital PDF (1.12 MB) parse | **1.198 s** → 834.6 pages/s | 1.166 s → 857.3 pages/s |
| 1,000-page digital PDF parse + deterministic extraction | **1.235 s** | 1.205 s |

Notes: cold includes one-time pool spawn + model load per Celery worker process; steady-state
throughput sits at ≈2.0 pages/s (north-star goal ≥2 pages/s, measured with run-to-run jitter).
Single-page documents run in-process behind a watchdog (~0.6–1.3 s warm). Host measurement; the
container smoke uses the same code path.

## Dataset kickoff (ADR-0005)

- Raw files under `eval/data/<subset>/` (135.3 MB; gitignored, never committed/redistributed).
- `eval/manifest.json`: sources, licenses, splits, seed 42, 375 file rows with byte sizes + SHA-256,
  GT files, per-subset canonical-field coverage and mapping notes.
- CORD-v2 (100 test rows, CC-BY-4.0): subtotal 65%, tax 43%, total 95%, line_items 100%; other fields
  absent from GT (0/100, excluded from downstream denominators).
- SROIE (100 test rows, CC-BY-4.0): date/supplier/total 100%; other fields absent from GT.
- InvoiceOCR-Synth (100 train rows, CC-BY-4.0): invoice_number 72%, date 100%, supplier 100%,
  customer 62%, currency 100%, subtotal/tax/total/line_items 100%.
- ConfBench (25 originals + 2 degradation variants = 75 PDFs, **CC-BY-NC-4.0 eval-only, not
  redistributed**): customer_name 100%, total 100%, line_items 92% (23/25); other fields absent.
- Idempotent rerun: 0 downloaded / 375 reused by SHA-256 (0.3 s, no network).

## Screenshot gate (observed, not just captured)

Run on the rebuilt compose stack (`docker compose up -d --build --wait`, clean volume) via
`cd apps/web && node scripts/screenshot-p2.mjs`; an independent vision pass inspected the PNGs:

| Artifact | Observed |
|---|---|
| `/var/tmp/opencode/shots/p2-sheet-extraction.png` | `invoice_two_sheet.xlsx` selected, `completed`; INV-XLSX-0001, Northwind Traders Ltd, Contoso Corp, $1,760.00, Consulting Hours + Travel, "2 sheet(s)"; no layout defects — **PASS** |
| `/var/tmp/opencode/shots/p2-ocr-extraction.png` | `scanned_invoice.jpg` selected, `completed`; INV-2026-0042, ACME SUPPLIES LTD, $1,320.00, Widget A, "OCR (1 page)"; no layout defects — **PASS** |
| `/var/tmp/opencode/shots/p2-multi-record.png` | `flat_invoices.csv` selected, `completed`; "3 records", "Multiple invoice records in this file — showing record 1 of 3.", INV-CSV-1001, $110.00; no layout defects — **PASS** |

## Review fixes verified (`dc234af`)

- **Timeouts:** in-process OCR runs behind a watchdog thread; pool OCR gets a wave-scaled batch
  budget capped by the document deadline and terminates the pool on timeout; spreadsheet/CSV,
  image-frame and PDF loops check the document deadline. Tests: single-page hung-engine TIMEOUT
  (`test_ocr.py`), deadline TIMEOUT, task timeout (`TIMEOUT` error code).
- **OCR evidence source:** deterministic evidence now carries the page's real `source`
  (`ocr` for scanned images/PDF pages, `text_layer` for digital PDFs); asserted in
  `test_format_matrix.py` + `test_ocr.py`.
- **Layout hardening:** earliest-anchor layout detection (flat vs key/value) + colon-label
  rejection + label-row/value-row pairing; regression test covers a key/value sheet with a
  horizontal summary label row and a values row below.
- **Column limits:** long invoice/supplier values are truncated to persisted column limits instead
  of failing with a DB error (`test_over_length_fields_are_truncated_not_crashing`).
- **Per-frame / aggregate image caps:** every TIFF/GIF frame is pixel-checked before decode and a
  cumulative pixel budget applies (`test_later_frame_pixel_cap_is_enforced`).
- **Merged cells:** worksheet XML is parsed with `iterparse` (no full-file materialisation), merged
  range count/area/column/cell caps raise `SHEET_LIMIT` before expansion; a cumulative work budget
  across overlapping ranges and per-row deadline checks bound CPU
  (`test_merged_cell_caps_and_range_limit`, `test_merged_cell_cumulative_work_budget_and_deadline`).
- **EU decimal parsing:** `1.234,56`, `12,50`, `1,234.56`, `1,234` handled deterministically
  (`test_value_parsers`).
- **OCR cache key:** includes OCR pipeline version, RapidOCR package version, preprocessing params
  and DPI bucket (`make_cache_key` tests).
- **Error hygiene:** no raw exception text in API-visible `error_message`
  (`test_unexpected_error_marks_document_failed` asserts generic message; `test_api_documents.py`).
- **Upload atomicity/names:** all files staged and magic-checked before any blob/row commit (no
  orphan blobs on validation/magic failures in a multi-file upload); >255-char filenames are
  truncated preserving the suffix (`test_invalid_second_file_leaves_no_orphan_blobs`,
  `test_long_filename_is_sanitized_and_accepted`). Residual: a non-ApiError DB failure after the
  phase-3 blob commit can leave an orphan blob (minor disk leak, tracked for P6 GC).
- **Near-duplicate flag (FR-1.7):** `documents.is_near_duplicate` (migration `dfdf907311e1`) set
  from perceptual dHash similarity (≤8/64 bits) and/or fuzzy invoice key (same supplier + same
  invoice number, or same supplier + date + total within 0.02/0.1% tolerance); exposed in API
  summary; tests in `test_format_matrix.py` + `test_dedupe.py`.
- **Per-page progress (FR-1.4):** `stage.extracting_text.progress` events carry
  `{phase, done, total}` for PDF text pages, OCR pages and sheets; `documents.progress` advances
  per phase bucket (≤43 updates per doc to avoid write amplification on 1,000-page files); asserted
  for multi-page PDF and 2-frame TIFF.
- **OCR empty result:** keeps a usable short text layer instead of discarding it
  (`test_pdf_ocr_empty_result_keeps_short_text_layer`); after a watchdog timeout the shared OCR
  engine singleton is reset so the hung call cannot wedge later documents.
- **Round-2 fix:** merged-cell cumulative work budget + deadline (R2 NEW-1); OCR engine reset after
  watchdog timeout (R1 note).
- **Deferred to Plan 6 (tracked, not P2 scope):** stale `processing` claim recovery after a worker
  crash (`docs/plans/06-security-reliability-perf.md` line 22–23, P1 handoff note).

## Test coverage summary (93 tests)

- `tests/test_format_matrix.py`: scanned PDF/PNG/JPG/EXIF JPG end-to-end (OCR fields, evidence
  `source="ocr"`, document_pages, processed_cache); 2-frame TIFF with per-page progress events;
  multi-page digital PDF with text progress events; 2-sheet XLSX; XLS; flat CSV multi-record
  (3 versions/records, `records[]`); key-value/table CSV; mixed multi-file upload; duplicate
  non-PDF; upload validation; hostile corpus (11 files → codes, zero partial rows/caches, worker
  healthy); timeout; near-duplicate image + fuzzy invoice key; long fields; long filename; orphan
  blob avoidance.
- `tests/test_ocr.py`, `test_pdf.py`, `test_images.py`, `test_tabular.py`, `test_classify.py`,
  `test_dedupe.py`: preprocessing/deskew, real degraded OCR, cache & key sensitivity, parallel
  pool, timeouts, OCR-empty fallback; PDF multi-page/selective OCR/caps/render/table hooks;
  images EXIF/frames/caps; tabular layouts/evidence/formula/BOM/caps/merged caps/EU decimals;
  classification; dedupe hashing + fuzzy matching.
- Existing Plan 1 tests (28) still green after the refactor.

## Scope / holds

- `git remote -v` empty (no push until P8); no `eval/data/`, `.env`, `.gguf`/`.onnx` tracked
  (`git ls-files` verified; `eval/data/`, `models/`, `.env*` gitignored).
- No secrets/models/datasets committed; `eval/manifest.json` metadata only.
- Approved scope additions: minimal web upload accept/records metadata + P2 screenshots,
  `scripts/bench_ingest.py`, `records[]` in document detail, near-duplicate flag, per-page progress.

## Review panel (P2)

- **Round 1 (4 lanes on `d8ffd6b`):** R1 CHANGES_REQUESTED (single-page OCR timeout blocking,
  evidence source, flat-layout hijack, over-length fields, per-frame pixel cap, EU decimals,
  stale-claim note, minors), R2 CHANGES_REQUESTED (exception leak, timeout bypass, merged-cell caps,
  minors), Q1 CHANGES_REQUESTED (missing FR-1.7 near-duplicate flag; missing FR-1.4 per-page
  progress), Q2 CHANGES_REQUESTED (bench numbers not yet in a committed artifact). All blocking/
  major findings addressed in `dc234af` + `a18f217`/`9327ec7`; stale-claim recovery confirmed
  tracked-deferred to P6.
- **Round 2 (5 lanes on `9327ec7`):** R1 **APPROVE**, Q2 **APPROVE**, Q1 **APPROVE**, Q3 fresh
  confirmation **APPROVE**, R2 CHANGES_REQUESTED (one new finding: cumulative merged-cell work
  unbounded) → fixed in `c194f29` (+ OCR engine reset after watchdog timeout).
- **Round 3 (final tip `264b9ad`):** R2 **APPROVE**, Q4 fresh confirmation **APPROVE** — zero
  unresolved blocking findings. Non-blocking residuals tracked in `state/handoff/latest.md`.
