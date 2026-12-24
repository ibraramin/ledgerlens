# PIPELINES — how a document flows through LedgerLens

Owner: docs-writer (P8) · Spec refs: `docs/specs/001-ledgerlens.md` §4 (FR-1..FR-7), §5, §7, §8, §10, §15 · Status: as implemented at `apps/api/ledgerlens/` (P7 tip). Every behaviour below is read from code or committed evaluation docs; where the spec and the implementation differ, the code is documented and the difference is noted inline.

## 1. Stage map

```
POST /api/v1/documents (multi-file)
  → upload validation (formats.py + storage.py + routes/documents.py)
  → Document(status=queued) + Job(type=process) → Celery `doc` queue
  → process_document (pipeline/tasks.py)
       claim queued→processing → parse_document (pipeline/ingest.py)
         PDF: pymupdf text layer + selective OCR (ai/ocr.py)
         image: PIL frames → OCR
         xlsx/xls/csv: tabular.py
       → extract_document (deterministic.py + fuse.py + ai/llm.py)
       → validate_record (validate.py + validation_service.py)
       → _persist_extraction (persist.py + findings.py)
       → refresh_document_search_text + index_document (indexing.py + ai/embeddings.py)
       → Document(completed) + review state + doc-chunks
  → review/correct/approve/reprocess + reconcile + export + search
```

Stages recorded on `documents.stage`: `queued → extracting_text → extracting_fields → validating → indexing → done | failed` (progress 5, 50, 80, 90, 100). Every transition writes `document_events` and publishes a best-effort Redis pub/sub event on channel `doc-events` (`events.py`).

## 2. Format support & ingestion

### 2.1 Accepted formats

`formats.py` (dependency-free so the API process never imports OCR/CV libraries):

| Extension | Kind | MIME | Magic check (first 16 bytes, `MAGIC_HEAD_BYTES`) |
|---|---|---|---|
| `.pdf` | pdf | `application/pdf` | starts with `%PDF-` |
| `.jpg` `.jpeg` | image | `image/jpeg` | starts with `FF D8 FF` |
| `.png` | image | `image/png` | 8-byte PNG signature |
| `.tif` `.tiff` | image | `image/tiff` | `II*\0`, `MM\0*`, BigTIFF `II+\0`, `MM\0+` |
| `.xlsx` | spreadsheet | OOXML | starts with `PK\x03\x04` |
| `.xls` | spreadsheet | `application/vnd.ms-excel` | OLE header `D0CF11E0A1B11AE1` |
| `.csv` | spreadsheet | `text/csv` | no signature — rejects heads starting with any known binary magic above |

### 2.2 Limits (defaults from `config.py`, env prefix `LL_`)

| Area | Setting | Default |
|---|---|---|
| Upload | `max_upload_mb` / `max_files_per_request` | 100 MB / 50 |
| PDF | `max_pdf_pages` | 1000 (exceeded → `FILE_TOO_LARGE`) |
| PDF render | `ocr_render_dpi` / `ocr_max_render_pixels` | 150 dpi / 20,000,000 px (scale reduced to fit budget) |
| Images | `max_image_pixels` / `max_image_frames` / `max_total_image_pixels` | 80,000,000 / 100 / 160,000,000 |
| Sheets | `max_sheets` / `max_rows_per_sheet` / `max_columns_per_sheet` / `max_cells_per_sheet` | 50 / 10,000 / 256 / 200,000 |
| XLSX archive | `max_xlsx_uncompressed_mb` / `max_zip_entries` / `max_zip_ratio` | 100 / 5000 / 200 (ratio checked on entries > 1 MB) |
| Merged cells | `max_merged_ranges` (+ area/cumulative work budget `2 × max_cells_per_sheet`) | 5000 |
| Records | `max_records_per_document` / `max_line_items` | 500 / 500 |
| OCR | `ocr_workers` / `ocr_worker_threads` / `ocr_page_timeout_s` / `ocr_min_text_chars` / `ocr_min_width_px` | 4 / 2 / 60 s / 25 / 1000 |
| Document | `document_timeout_s` | 600 s (deadline threaded through parsing, OCR, extraction, indexing) |

### 2.3 Two-phase (three-step) upload

`upload_documents` in `api/routes/documents.py` returns 202 (or 200 when every file was an exact duplicate):

1. **Phase 1 — names only (no side effects).** Request guards: no files → 400 `NO_FILES`; more than `max_files_per_request` (50) files → 400 `TOO_MANY_FILES`; `batch_name` > 255 characters → 422 `VALIDATION_ERROR`. Each filename is sanitized to a display basename (`Path(...).name`, backslashes normalized, ≤ 255 chars keeping the suffix) and the lowercased extension must be in `EXTENSION_FORMAT` → else 415 `UNSUPPORTED_TYPE`.
2. **Phase 2 — stage every file** to `tmp/<uuid>.part` while streaming SHA-256 (`BlobStore.stage`, 1 MiB chunks):
   - overflow of `max_upload_mb` → 413 `FILE_TOO_LARGE`;
   - zero bytes → 422 `EMPTY_FILE`;
   - magic mismatch → 415 `MAGIC_MISMATCH`.
   Any failure deletes all staged temp files before any blob or row is committed.
3. **Phase 3 — dedupe + persist** under a Postgres transaction-scoped advisory lock (`BLOB_GC_LOCK_KEY = 817263541`, shared with orphan GC):
   - existing `Document.sha256` → returned in `duplicates[]` (no reprocess, no new row);
   - otherwise the blob moves to content-addressed `blobs/<sha[0:2]>/<sha256>.<ext>` (reuse refreshes file mtime), and a `Document(status=queued)`, `Job(type=process, attempt=1, max_attempts=3, queue=doc)` and `document.uploaded` event are written;
   - unique-constraint races re-check and return the existing document as a duplicate.
   Temp files are always deleted; `process_document.delay()` is called per created document (a broker failure leaves the document queued). Status is 202 when at least one document was created, 200 otherwise.

### 2.4 Error taxonomy

Upload errors are `ApiError` responses in the standard `{error:{code,message,...}}` envelope; pipeline errors are `PipelineError` (`pipeline/errors.py`) which always ends the document as `status=failed` with `error_code`/`error_message`. The worker's catch-all `INTERNAL_ERROR` message is generic ("Internal error while processing document") — exception text is never exposed.

| Code | Where raised | Meaning |
|---|---|---|
| `UNSUPPORTED_TYPE` | upload 415 / ingest | extension not allowlisted |
| `MAGIC_MISMATCH` | upload 415 | content signature does not match extension |
| `EMPTY_FILE` | upload 422 | zero-byte upload |
| `FILE_TOO_LARGE` | upload 413 / PDF parser | > 100 MB or > `max_pdf_pages` pages |
| `UNREADABLE_PDF` | `pipeline/pdf.py` | cannot open, zero pages, or PDF needed repair (`is_repaired`) |
| `ENCRYPTED_PDF` | `pipeline/pdf.py` | password-protected (`doc.needs_pass`) |
| `CORRUPT_FILE` | images / tabular | undecodable image or frame; corrupt XLSX/XLS; XLSX archive has no `xl/workbook.xml`; rendered page PNG undecodable |
| `IMAGE_TOO_LARGE` | `pipeline/images.py` | pixel cap per frame, frame count, total-pixel budget, PIL decompression bomb |
| `UNSUPPORTED_ENCODING` | `pipeline/tabular.py` (CSV) | no encoding detected or content not text (control chars > 2 % / U+FFFD) |
| `SHEET_LIMIT` | `pipeline/tabular.py` | sheets/rows/columns/cells/merged ranges/merged work budget/zip entries/ratio/uncompressed size/record cap |
| `NO_TEXT_FOUND` | ingest / tabular | no text layer or OCR text; empty/blank CSV or workbook; no rows |
| `TIMEOUT` | ingest / pdf / images / ocr / indexing | document deadline, per-page OCR watchdog/pool budget, or Celery `SoftTimeLimitExceeded` |
| `INTERNAL_ERROR` | `tasks.py` boundary | unexpected exception or exhausted transient retries |
| `STALE_CLAIM` | `pipeline/recovery.py` | processing claim expired after worker loss and attempts exhausted |

Hostile-file behaviour is structural, not crash-based: every fixture in the committed hostile corpus (`scripts/gen_fixtures.py`: truncated/encrypted/too-many-pages PDF, corrupt/blank XLSX/XLS/PNG, image bomb, zip bomb, bad-encoding CSV) ends in a structured failure or upload rejection and the worker stays healthy. In the P7 full run, 555 documents completed with 0 unexpected failures and 5 expected hostile rejections (empty, wrong magic, corrupt PDF, truncated PNG, blank PDF) — `docs/EVALUATION.md`.

## 3. Digital PDF parsing (`pipeline/pdf.py`)

- **Open & guard**: PyMuPDF `open` failure → `UNREADABLE_PDF`; `needs_pass` → `ENCRYPTED_PDF`; `is_repaired` (truncated/damaged needing repair) → `UNREADABLE_PDF`; zero pages → `UNREADABLE_PDF`; `page_count > max_pdf_pages` → `FILE_TOO_LARGE`.
- **Line reconstruction** from `page.get_text("words")`:
  - drop blank words, sort by `(y0, x0)`;
  - group into visual rows when `|y0 - row_y0| ≤ 3.0 pt`;
  - sort each row by `x0`; a horizontal gap `> 10.0 pt` inserts `min(16, 2 + int(gap/8))` spaces (keeps column tables regex-parseable), any smaller gap inserts one space.
- **Blocks / evidence**: `page.get_text("blocks")`, text blocks only (`btype == 0`), non-empty text, bbox normalized to 0–1 page coordinates and rounded to 4 dp. Page `width`/`height` are PDF points (fallback 1.0).
- **Scanned-page detection**: a page needs OCR when its stripped reconstructed text is `< ocr_min_text_chars` (25).
- **Selective OCR**: pages flagged `needs_ocr` are rendered in batches of 16 (`OCR_RENDER_BATCH`) at `ocr_render_dpi` with pixel-budget scaling, then sent through the shared OCR runner. If OCR returns empty text on a page that still has some text layer, the text layer is kept and `quality.ocr_empty=True` plus `ocr_mean_conf` are recorded.
- **Summary fields**: `has_text_layer` = any `text_layer` page with non-empty text; `ocr_used`/`ocr_pages` counted; `quality_score` = mean OCR `quality.score` over OCR pages; if no page has any text → `NO_TEXT_FOUND`.
- **Progress**: the per-page callback `(done, total)` drives the `text` phase and OCR drives the `ocr` phase; `tasks.py` maps these to progress 5–30 and 30–48, clamped 5–49, monotonic, one commit per progress bucket (≤ 43 commits per document).
- **Tables**: `extract_page_tables` (PyMuPDF `find_tables`, pdfplumber fallback) exists as a hook but is not invoked by the current pipeline; PDF extraction evidence comes from reconstructed lines and blocks.

## 4. OCR pipeline (`ai/ocr.py`)

- **Engine**: RapidOCR (ONNX runtime, CPU) with bundled PP-OCRv6 small models installed via the `rapidocr` package (no runtime download). `ENGINE_NAME="rapidocr"`, `OCR_PIPELINE_VERSION="ocr-v2"`; the package version is read from importlib metadata and enters the cache key.
- **Engine selection (v1.1, ADR-0006)**: `LL_OCR_ENGINE` accepts `rapidocr` (default), `glm_ocr` or `paddleocr_vl` (unknown/blank normalises to `rapidocr`; `config.py::normalize_ocr_engine`). `LL_OCR_ENGINE_FALLBACK` defaults to `rapidocr`; an explicitly blank value disables per-page fallback. Remote engines (`ai/ocr_vlm.py`) use `LL_OCR_VLM_BASE_URL`, `LL_OCR_VLM_MODEL`, `LL_OCR_VLM_API_KEY` (loopback hosts need no key; `ocr_vlm_timeout_s=90`, `ocr_vlm_max_retries=1`, prompt version `vlm-direct-v1`). `glm_ocr` speaks OpenAI-compatible `/v1/chat/completions` when the base URL ends in `/v1`, otherwise native Ollama `/api/chat`; `paddleocr_vl` speaks OpenAI-compatible chat completions. They receive the rendered page PNG directly (no RapidOCR preprocessing or spawn pool), normalise markdown/HTML-table/JSON-block responses to ordered plain OCR lines with `conf=None` (`markdown_to_lines`, `parse_ocr_blocks`), and record `engine_requested`, `engine_used`, `fallback`, `fallback_reason` in page quality metadata (`_build_remote_result`).
- **Fallback chain**: `_run_ocr_pages_with_fallback` tries the primary engine per page; on timeout/error it retries the configured fallback engine for that page (recording the fallback reason) and only raises `TIMEOUT`/`OCR_ENGINE_ERROR` when the chain is exhausted. Remote-engine pages run sequentially (no process pool). The default local stack uses `rapidocr` with no remote calls; the v1.1 engine ablation (`docs/EVALUATION.md`) kept RapidOCR as default.
- **Preprocessing** (`preprocess_for_ocr`, OpenCV, deterministic):
  - **grayscale** conversion of the BGR frame;
  - **upscale** only when width `< ocr_min_width_px` (1000): `scale = min(2.0, 1000/width)`, applied when `> 1.05` with cubic interpolation;
  - **deskew** via projection-profile variance (`detect_skew_angle`): ±10° at 1°, then ±0.75/0.5/0.25° refinement on a ≤ 400 px ink mask; returns 0 when below 0.5° or variance gain ≤ 1 %; image rotated when `|angle| ≥ 0.4`;
  - **conditional light denoise** (`fastNlMeansDenoisingColored`) only when measured noise level ≥ 8.0;
  - quality metrics stored per page: input/output size, dpi estimate (metadata hint in 30–1200 dpi, else `width/8.5`), blur variance (Laplacian), noise level, skew angle, upscale, denoised, preprocessed. `LL_OCR_PREPROCESS=false` disables every step.
- **Result building**: each OCR line becomes a block `{text, bbox (normalized, clamped 0–1, 4 dp), conf}`. Page text is rebuilt as y-grouped rows: centre-y tolerance `max(5.0, 0.4 × row height)`; gap `> 1.2 × height` inserts `min(16, 2 + gap/(0.6 × height))` spaces, `> 0.25 × height` inserts one space. Page `quality.score = 0.75 × mean_conf + 0.15 × min(1, blur_var/400) + 0.10 × min(1, dpi/150)`.
- **Execution** (`run_ocr_pages`):
  - pages are cache-checked first; misses only are processed;
  - misses run in a persistent **spawn process pool** (`LL_OCR_WORKERS=4` processes × `LL_OCR_WORKER_THREADS=2` onnxruntime threads; workers set `OMP/OPENBLAS/MKL_NUM_THREADS=1`), sized `max(workers, ocr_workers)`;
  - the pool is used only when > 1 page misses, the engine is rapidocr, and the current process is **not daemonic** — Celery prefork task children are daemonic, so there the runner falls back to the in-process path (page-parallel across concurrent documents instead);
  - pool workers are terminated on timeout (`shutdown_ocr_pool`); batch budget = `ocr_page_timeout_s × waves`, always capped by the document deadline;
  - the in-process path runs each page in a daemon **watchdog thread** bounded by `min(ocr_page_timeout_s, remaining deadline)`; on timeout the engine singleton is reset (`reset_ocr_engine`) so a wedged engine cannot poison later tasks;
  - `OCR_PAGES` metric counts processed pages.
- **Cache key** (`make_cache_key`): `ocr:` + SHA-256 of `ocr-v2 | <engine identity> | preprocess=0|1 | w=<min_width> | dpi_bucket=<round(dpi/25)> | png_bytes`, stored in `processed_cache` via the task's `_DbCache`. RapidOCR's identity remains `rapidocr:<version>` (existing keys stay stable); remote engines use `<engine>:<model>:<prompt_version>:<protocol>` (`ai/ocr_vlm.py::engine_cache_identity`). Only misses are re-OCR'd.
- **Measured** (`docs/BENCHMARKS.md`, 16-core CPU, 8 scanned pages): warm pool **2.137 pages/s** (median of 3, range 2.114–2.148; 4 workers × 2 threads), cold 1.602 pages/s including ~5 s model load.
- **Preprocess ablation** (`docs/EVALUATION.md`, 30 synthetic scans across JPG/PDF/PNG/TIFF): preprocessing on = 99.57 % scalar exact / **96.67 % table exact** / 0.661 s per doc; off = 100 % scalar / **23.33 % table exact** / 0.604 s per doc — preprocessing is kept for geometry/deskew correctness.

## 5. Spreadsheets & CSV (`pipeline/tabular.py`)

- **XLSX**:
  - zip guard first: entries ≤ 5000, uncompressed total ≤ 100 MB, compression ratio ≤ 200 (checked on entries > 1 MB), `xl/workbook.xml` present (else `CORRUPT_FILE`) — all cap violations → `SHEET_LIMIT`;
  - merged-cell ranges are streamed from worksheet XML with `ElementTree.iterparse` (workbook metadata parts > 2 MB or > 5000 ranges → `SHEET_LIMIT`); applying merged values enforces the column cap, per-range area cap, a cumulative visited-cell work budget of `2 × max_cells_per_sheet`, the sheet cell cap, and the deadline;
  - the workbook is opened **twice** with `openpyxl(read_only=True)`: once `data_only=True` for cached values and once `data_only=False` to detect formulas;
  - formula cells whose cached value is missing are counted and warned (`formula_without_cached_value:<Sheet!Cell>`, first 20 + `+N more`); formulas are **never executed**;
  - rows > 10k, columns > 256, cells > 200k, sheets > 50 → `SHEET_LIMIT`.
- **XLS**: `xlrd.open_workbook(on_demand=True)`; same sheet/row/column/cell caps; dates converted with `xldate_as_datetime`; merged cells are not loaded (formatting_info is off).
- **CSV**:
  - empty → `NO_TEXT_FOUND`;
  - decode BOM UTF-8-SIG / UTF-16, else `charset_normalizer`; undecodable or binary-looking (control chars > max(2, 2 %) or U+FFFD) → `UNSUPPORTED_ENCODING`;
  - delimiter sniffed from the first 20 lines across `, ; \t |` with `csv.Sniffer`, fallback to the most frequent delimiter on the first non-empty line, else `,`;
  - same row/column/cell caps; one sheet named after the file stem.
- **Layout detection** (`_detect_sheet_layout`): the earliest anchor row wins, so a summary label row near the bottom of a KV sheet is never read as a flat header. An anchor is a **flat table** header (≥ 2 canonical column labels, ≥ 70 % label cells, no inline values, no numeric cells, and at least one of invoice_number / invoice_date / supplier_name / total) or a **key-value / line-item** row (line-item header with ≥ 2 line columns and description or qty+amount, or any label+value pair row).
  - **Flat table** → one record per non-empty data row after the header (repeated headers skipped); optional line-item columns add one line item per row; > `max_records_per_document` (500) records → `SHEET_LIMIT`.
  - **KV** → find the first line-item table header; read rows until a blank row after data started or a summary label (`subtotal/tax/total/currency/due_date`); pair a label-only row (`Subtotal: | Tax: | Total:`) with the numeric row below when ≥ 2 pairs resolve; scan remaining cells as label → next-non-empty-cell pairs (inline `Label: value` supported). One record per sheet.
- **Values**: numeric text is normalised for US and EU separators (`1,234.56` → 1234.56; `1.234,56` → 1234.56; `12,50` → 12.50; `1,234` → 1234; currency tokens stripped; parentheses = negative); amounts 2 dp, quantities/rates 4 dp; dates → ISO-8601; currency → ISO-4217. Unmapped cells ignored, missing fields stay `null`; first occurrence of a field wins. Field confidence 0.95, line-item fields 0.9, `line_items` 0.9, `overall` = mean of positive confidences; evidence is `{source: "spreadsheet", sheet, cell}` with A1 references.
- **Multi-record persistence**: a flat document yields one envelope per record and `_persist_extraction` writes sequential `extraction_versions` rows (all `is_current=True` for the latest run), one `invoice_records` row per `record_index`, and validation/findings per record. `GET /documents/{id}` mirrors record 0 at top level and lists `records[]`.
- Sheets persist as `document_pages` rows with `source="sheet"`, `blocks` = raw row arrays, `width`/`height` = column/row counts, `quality` = sheet name, counts, warnings and encoding/delimiter/merged/formula metadata. Spreadsheets never call the LLM (`llm_reason: spreadsheet_deterministic`); `doc_type` is classified then overwritten with the same value on every record.

## 6. Classification & extraction

### 6.1 Canonical envelope (spec §7)

`{data{...13 scalars + line_items[]}, confidence{field: 0–1, overall}, evidence{path: [{page, bbox, snippet, source, via?, line?}]}, line_item_confidence[], warnings[]}`. `null` means not found/uncertain, never a guess. Manual evidence is `{"source":"manual"}`; spreadsheet evidence is `{source, sheet, cell}`; deterministic evidence carries `via="deterministic"` and LLM evidence `via="llm"` + `line`.

### 6.2 Classification (`pipeline/classify.py`)

Deterministic regex signals over page text + sheet cells: strong invoice phrases (`tax invoice`, `invoice no/date`, `bill from/to`, `total due`, …), weak `invoice`, receipt phrases, other-document phrases (`delivery confirmation`, `statement`, `purchase order`, …). Spreadsheet with any field/line-item/invoice signal → `spreadsheet_invoice`, else receipt/other/unknown. Non-spreadsheet: strong invoice or (weak invoice and no other signal) → `invoice`; receipt; other; fields present → `invoice`; else `unknown`. `unknown` may be refined by the LLM tier (see fusion). Non-invoice types trigger `NO_EXTRACTION` in validation.

### 6.3 Tier A — deterministic extractor v1 (`pipeline/deterministic.py`)

Label-anchored regex over the joined page text; first match wins; unrecognised values stay `null`. Covers invoice number (three pattern families, 2–30 chars `[A-Z0-9_/-]`), invoice date and due date (label-anchored only, never a bare date), supplier/customer labels, explicit `<who> address:` lines (conf 0.88) or hint-gated section address under the label (conf 0.65), tax id (VAT/GSTIN/ABN/TIN…), subtotal/tax/strong total (`grand total`, `total due`, `amount due`, `invoice total`, …) with a Sub/Net prefix guard against generic `total`, currency (code or symbol), and line items. Line-item rows need ≥ 2 spaces between columns (`description  qty  [@]unit  amount  [tax%]`) with an amount-only receipt-row fallback; summary keywords (subtotal/tax/balance/amount due/…) are skipped; max 500. Confidence: 0.9 for labelled header/total/currency fields, 0.85 customer/tax id/line_items, 0.88 explicit address, 0.65 section address; `overall` = mean of positive confidences. **Totals-in-words cross-check**: parses English words incl. `NN/100` and `<words> cents`; match within `max(0.02, 0.1 %)` adds +0.05 (cap 0.97), mismatch multiplies by 0.8 and emits `totals_in_words_mismatch: words=… total=…`. Evidence is emitted only when the value (or raw amount token) resolves to a block/bbox.

### 6.4 Tier B — local LLM (`ai/llm.py`, `ai/prompting.py`, `ai/schema.py`)

- **Provider**: OpenAI-compatible client for llama.cpp server (default `LL_LLM_BASE_URL=http://127.0.0.1:8081/v1`, `LL_LLM_MODEL=qwen3-4b-instruct-2507`, Qwen3-4B-Instruct-2507 Q4_K_M). **v1.1 (ADR-0006):** any OpenAI-compatible endpoint/model can be selected via env — `LL_LLM_BASE_URL`, `LL_LLM_MODEL`, `LL_LLM_API_KEY`, `LL_LLM_API_STYLE` (`chat_completions` default, or `responses` which POSTs `/responses` with `instructions`/`input`/`text.format.json_schema` and the strict derived schema `responses_strict_schema` from `ai/schema.py`: `additionalProperties: false` everywhere and `field_refs` enumerated over the 13 scalar field paths), optional `LL_LLM_EXTRA_HEADERS` (JSON object; invalid values fall back to `{}`) and `LL_LLM_SESSION_ID` (sent as `x-session-id`, generated per provider instance when blank). The local Qwen defaults are unchanged and no vendor is hardwired. `/chat/completions` uses `response_format` strict `json_schema` (`INVOICE_JSON_SCHEMA`, all properties required, nullable counterparts, no extras), `temperature=0`, `stream=false`, max tokens 1536. Parses only JSON objects (`parse_llm_json` rejects prose, fences, NaN/Inf). Retries only on `{408,429,500,502,503,504}`, timeouts and transport errors (`llm_max_retries=1`, backoff 0.25 s × (attempt + 1), every attempt clamped to the remaining deadline). Non-retryable 4xx returns immediately. In-process calls serialized by a lock. **Never raises**: failures return `LlmResult(ok=False, error=...)`.
- **Queue mode**: with `LL_LLM_QUEUE_ENABLED=true`, calls are dispatched to `ledgerlens.llm_complete` on the dedicated `llm` queue (single-concurrency worker, Redis result backend) and awaited with `allow_join_result()` for at most remaining budget + 1 s; failure returns `llm_queue_unavailable:<ExcType>` and the deterministic result stands.
- **Prompting** (`extract-invoice-v1`, files `ai/prompts/extract_invoice.v1_{system,user}.md`): pages' text lines get stable refs `p<page>:L<line>` (max 400 chars/line); lines are chunked under `input_budget = max(256, 4096 − 1536 − 700) = 1860` estimated tokens (`ceil(len/4)+1`), max 4 chunks; only lines actually shown to the model enter `line_map`. Ref → bbox via `_line_bbox`: smallest containing block, else union of blocks contained in the line (OCR rows merge column blocks); lines without a bbox cannot resolve.
- **Evidence gate** (`resolve_evidence` + `_value_supported`): a non-null LLM scalar or line-item value is accepted only when at least one cited ref resolves to a real page/bbox **and** the snippet supports the typed value — dates parsed equal, currency code/symbol, numbers within `max(0.02, 0.1 %)`, strings compact-alphanumeric substring or (len ≥ 8) difflib ratio ≥ 0.85. Rejected values become `null` + `llm:<field> rejected (...)` warning. `document_type` without refs is accepted as a hint at confidence 0.6. Accepted LLM fields get confidence 0.82 (`line_items` 0.8).
- **Chunk merge**: first non-empty value per scalar across chunks; positional `line_items` refs attached when counts match; per-chunk failure records errors and continues (except 4xx, which stops). `raw_response_digest` = SHA-256 of the `|`-joined SHA-256 digests of raw chunk responses (persisted on `extraction_versions` for non-deterministic providers). Per-chunk cache in `processed_cache`: `llm:` + sha256(`doc_sha|prompt_version|model|chunk:<i>|sha256(chunk_user)`) truncated to 60 hex chars. Total budget `llm_total_budget_s=90 s` (also capped by document deadline); remaining ≤ 1 s → `llm_budget_exhausted`.
- **Prompt-injection defenses**: document text is untrusted data — fence tokens and control characters stripped, `U+2028/2029` normalised, length capped 8000 chars, any line matching instruction-like patterns ("ignore previous instructions", "system note/override", "you are now", "reveal prompt", "set/change/override total/supplier/…", "supplier to …") is replaced with `[redacted untrusted instruction]`; the system prompt wraps lines in `<<<UNTRUSTED_DOCUMENT>>> … <<<END_UNTRUSTED_DOCUMENT>>>` and orders the model to ignore instructions; output is schema-constrained then re-validated by `canonicalize_llm_output`; the evidence gate rejects uncited/injected values. Eval: **0 leaks across 5 injection documents** (deterministic and hybrid), `docs/EVALUATION.md`.

### 6.5 Fusion & auto policy (`pipeline/fuse.py`)

Policy (`should_run_llm` returns `(run, reason)`): `mode_never` → no; spreadsheet → `spreadsheet_deterministic`; `mode_always` → yes; no pages → `no_pages`; **OCR share ≥ `llm_ocr_share_threshold` 0.5** → `ocr_share`; fewer than `llm_min_core_coverage` 4 of 5 core fields (invoice_number, invoice_date, supplier_name, currency, total) → `low_core_coverage`; no line items → `no_line_items`; line-item math/subtotal inconsistency → `line_items_inconsistent`; `document_type` null/unknown → `ambiguous_doc_type`; else `coverage_sufficient`.

Field-level truth table (`_merge_envelopes`, evidence merged up to 4 entries with `via` tags):

| Situation | Result |
|---|---|
| both null | null, confidence 0 |
| deterministic present, LLM null | deterministic kept (LLM null never erases) |
| deterministic null, LLM present | LLM accepted at `max(0, llm_conf − 0.05)` + `llm_filled:<field>` warning (except document_type) |
| `document_type == unknown` | LLM value at `llm_conf − 0.05` |
| both agree | deterministic value, confidence `min(0.97, max(det, llm) + 0.04)`, both evidence trails |
| conflict | prefer **LLM** when OCR was used and OCR share ≥ 0.5, else **deterministic**; preferred LLM `llm_conf − 0.04`, preferred deterministic `det_conf × 0.9`; `conflict:<field>` warning + entry in `meta.differences` |
| line items | both-empty / one-side (LLM-only at −0.05, `llm_filled:line_items`) / equivalent rows merged field-by-field with the same policy / count mismatch → whole list conflict preferring LLM only on OCR-heavy content |

If the LLM tier fails or returns nothing, the deterministic envelope is returned unchanged with warning `llm_fallback:<error>`. `meta` records `llm_called/ok/error/reason/chunks/cache_hits`, `provider` (`deterministic` | `hybrid`), `model`, `prompt_version`, `raw_response_digest`, `runtime_ms`, `llm_accepted_fields`, `differences`. `extraction_versions.provider` stores that provider; `model`/`prompt_version`/`runtime_ms`/`raw_response_digest` are null for deterministic versions. Eval ablation on the shared 180-doc sample: deterministic macro exact 0.679 / F1 0.776 / table 65.6 % → hybrid 0.797 / 0.859 / 71.1 %.

## 7. Validation, findings & duplicates

### 7.1 Rule registry (all 18 rules, `pipeline/validate.py` `RULE_SPECS`)

| Code | Severity | Blocks auto-approval | What the evaluator checks |
|---|---|---|---|
| `MISSING_REQUIRED_FIELD` | error | yes | each of invoice_number, invoice_date, supplier_name, total missing/null |
| `CURRENCY_MISSING` | warning | yes | currency null while subtotal/tax/total present |
| `INVALID_FIELD_FORMAT` | error | yes | dates not strict ISO; currency not a 3-letter uppercase code in `CURRENCY_CODES`; non-numeric or negative subtotal/tax/total; malformed line item, missing description, missing/invalid/negative amount, quantity ≤ 0, unit_price < 0, tax_rate outside 0–100 |
| `DATE_OUT_OF_RANGE` | warning | no | invoice_date/due_date > today + 30 days or year < 2000 |
| `LINE_ITEM_MATH` | warning | yes | `qty × unit_price ≠ amount` beyond tolerance (all three present) |
| `SUBTOTAL_MISMATCH` | error | yes | Σ line amounts ≠ subtotal beyond tolerance |
| `TOTAL_MISMATCH` | error | yes | `subtotal + tax ≠ total` (tax treated as 0 if null); tax-inclusive variant accepted when `tax` present and total ≈ subtotal |
| `INCOMPLETE_TOTALS` | warning | yes | subtotal or tax missing (exempt when subtotal present, tax null and total ≈ subtotal) |
| `TAX_RATE_MISMATCH` | warning | no | exactly one distinct line tax_rate; `rate × subtotal / 100 ≠ tax` |
| `DUPLICATE_INVOICE` | error | yes | another document's record with matching canonical supplier (legal suffix stripped, trigram ≥ 0.85) and equal normalized invoice number |
| `POSSIBLE_DUPLICATE` | warning | yes | same supplier + same date + total within tolerance with a different invoice number; or the near-duplicate flag (perceptual hash / fuzzy invoice key) when no key match exists |
| `DUPLICATE_FILE` | info | no | fires only when `documents.duplicate_of` is set on the analysed document |
| `DUPLICATE_LINE_ITEM` | warning | no | identical normalized description + amount repeated within the record |
| `LOW_CONFIDENCE_FIELD` | warning | yes | present core field (number, date, supplier, currency, total) has confidence < 0.70 |
| `LOW_OCR_QUALITY` | warning | yes | OCR page `quality.score < 0.60` or `mean_conf < 0.60` (max 3 findings) |
| `UNREADABLE_PAGES` | warning | yes | non-sheet page with < 10 stripped chars after OCR (max 3) |
| `NO_EXTRACTION` | error | yes | `document_type` not invoice-like, or invoice-like with no required field, no subtotal and no line items (short-circuits all other rules) |
| `CROSS_DOC_MISMATCH` | error | yes | each stored reconciliation mismatch for this source document/record (fields, paired line-item differences, unmatched source/target) |

Thresholds come from `Thresholds.from_settings`: `validation_abs_tol=0.02`, `validation_rel_tol=0.001` (tolerance = `max(abs_tol, |expected| × rel_tol)`); `low_confidence_threshold=0.70`; `low_ocr_quality_threshold=0.60`; `low_ocr_mean_conf_threshold=0.60`; `unreadable_page_min_chars=10`; `date_max_future_days=30`; `date_min_year=2000`; `duplicate_supplier_similarity=0.85`. Findings are returned in registry order.

Duplicate context (`validation_service.py`): candidates are other documents' `invoice_records` matching equal normalized supplier OR equal normalized invoice number OR (same date and total within tolerance), limit 1000; near-duplicate detection scans other documents for dHash distance ≤ 8/64 on the stored `metadata.perceptual_hash` or `fuzzy_invoice_match` (same supplier + same number, or same supplier + date + total tolerance). `CROSS_DOC_MISMATCH` context reads `reconciliations` where the document is the source and status ≠ matched (cap 100 mismatches). In the P7 run validation detection was 64/64 deterministic and 27/27 hybrid; false-positive rate 1/72 and 2/23 clean docs (OCR noise).

### 7.2 Findings identity & diff semantics (`pipeline/findings.py`)

Identity key inside `(document_id, record_index)` is `(rule_code, field, expected[:255], actual[:255])`. `sync_findings` on each validation pass: same-key open → kept open (message/severity/detail/version refreshed); same-key ignored → kept ignored; same-key manually resolved (`resolution_note != AUTO_RESOLVE_NOTE`) → kept resolved; same-key auto-resolved → **re-opened**; no row → new open finding. Open rows whose rule did not fire → auto-resolved with note `"Auto-resolved: condition no longer present"`, `resolved_by="system-auto"`. History is never deleted.

`needs_review` ⇔ at least one open finding whose rule has `blocks_auto_approval=True`. `recompute_review_state`: blocking → `needs_review=True`, `review_status=pending`; no blocking → `needs_review=False`, `review_status=auto_approved` unless already manually `approved`. Resolution (`POST /documents/{id}/findings/{fid}/resolve`): finding must be open (409 `FINDING_NOT_OPEN`), non-empty note required (422 `VALIDATION_ERROR`, stored ≤ 500), sets `resolved` or `ignored` with `resolved_by="user"`, recomputes review state, writes `finding.resolved` / `finding.ignored`. Approval (`POST /documents/{id}/approve`): only completed docs (409 `WRONG_STATE`), requires zero open blocking findings (409 `OPEN_FINDINGS` with `details.open_blocking`), sets `review_status=approved`, `needs_review=False`, event `document.approved`.

## 8. Corrections, versions, review & reprocess

- **PATCH `/api/v1/documents/{id}/extraction`** (`api/routes/extraction.py`): completes-only (409 `WRONG_STATE`), row-locked with `SELECT … FOR UPDATE` to serialize version numbering. Accepts `fields` (13 scalar fields) + optional `line_items` (≤ 500) + `reason`; values normalised (dates → ISO, currency → ISO-4217 in `CURRENCY_CODES`, money 2 dp, quantities 4 dp; invalid → 422 `VALIDATION_ERROR`). Changed non-null fields get confidence 1.0 and evidence `[{"source":"manual"}]`; cleared fields get 0.0 and evidence removed; `overall` recomputed. No changes → returns the detail without creating a version. Otherwise creates a new `extraction_versions` row (`origin="manual"`, `provider="manual"`, `created_by="user"`, previous `is_current=False`, warnings copied), updates `invoice_records` + `line_items`, refreshes `metadata.search_text` (so corrections are searchable in the canonical keyword leg), re-runs near-duplicate + validation + `sync_findings`, recomputes review state, audits `extraction.updated` (`changed_fields`, `reason`, `findings`, `needs_review`). Existing chunks/embeddings and reconciliations are not regenerated by PATCH.
- **POST `/documents/{id}/revalidate`**: completed-only; re-validates every current record, refreshes near-duplicate flag, diffs findings, event `validation.revalidated`.
- **POST `/documents/{id}/reprocess`**: 409 `ALREADY_PROCESSING` if queued/processing; otherwise resets the document to `queued` (clears error fields), adds `Job(type="reprocess", attempt=1, max_attempts=3)`, audits `document.reprocess_requested`, enqueues `process_document`. The re-run writes new versions with `origin="reprocess"` (per-record sequential versions, prior `is_current=False`), reuses caches (OCR page cache, LLM chunk cache, embedding cache) and updates the existing `invoice_records` rows.
- **GET `/documents/{id}/history`**: versions (provider, model, prompt_version, runtime_ms, raw_response_digest, data, confidence), events (first 1000), all findings incl. resolved/ignored.
- **Exact duplicates at upload** return the existing document (`duplicates[]`, response `duplicate_of` = its id); no second document/job is created.

## 9. Indexing & search

- **Chunking** (`pipeline/indexing.py`, `CHUNKER_VERSION="chunk-v1"`): per `document_pages` row in page order, whitespace-token windows of `chunk_max_tokens=400` with `chunk_overlap_tokens=60`; chunks never cross page boundaries; `chunk_index` sequential across the document (`(document_id, chunk_index)` unique). Token count = tokens in window.
- **Embeddings** (`ai/embeddings.py`): fastembed ONNX `google/embeddinggemma-300m`, 768-d, batched (16); model must be cached locally else fallback `HashEmbeddingProvider` (`hash-768-v1`, deterministic blake2b hashed word/trigram counts, normalised) when `embeddings_hash_fallback=true`. Per-chunk embedding cache in `processed_cache` key `emb:` + sha256(`model|content`); unchanged chunks with the same content + model reuse the existing vector; `embedding_model` is stored per chunk and semantic search filters on it. Embedding failure degrades the document to keyword-only (`embedding_failed=true`). Index deletes and rewrites all `document_chunks` for the document, writes `document.indexed` and `metadata.indexing` (chunker, counts, reused, fallback, duration).
- **Document search text**: `refresh_document_search_text` builds `metadata.search_text` from filename + canonical fields + money fields + line descriptions/amounts (≤ 200,000 chars); the generated `documents.search_vector` and `document_chunks.tsv` (tsvector) are the tsvector fallback legs.
- **Keyword leg** (`search_keyword`): ParadeDB BM25 (`document_chunks.content ||| terms`, `pdb.score`) with `tsvector` + `websearch_to_tsquery('simple')` fallback on SQL error; query sanitised to ≤ 32 `[A-Za-z0-9][A-Za-z0-9._/-]*` terms (≤ 100 chars each). A second **canonical document leg** queries `documents.search_vector` (`websearch_to_tsquery('simple')`, `ts_rank_cd`) so corrected canonical fields match even if absent from page text; results merged by best score (one candidate per doc, `bm25` field populated).
- **Semantic leg**: query embedded with the same provider; `1 − (embedding <=> query_vector)` cosine similarity over non-null vectors of the active model, `SET LOCAL hnsw.ef_search = 64` (`hnsw_ef_search`).
- **Hybrid**: each leg is collapsed to its best chunk per document (`group_best_by_document`), then document-level **RRF** with `k=60` (`rrf_k`): `Σ 1/(k + rank)` over legs; score breakdown exposes `bm25`, `vector`, `rrf`, `rerank`.
- **Rerank** (optional `rerank=true`, default off): top `reranker_top_k=25` candidates scored by `bge-reranker-base` cross-encoder via fastembed (fallback `lexical-overlap-v1`); tail keeps base order; reranker errors keep the base ranking. Reranked result lists paginate with a position cursor; non-reranked lists use a `(score, document_id)` keyset cursor. Cursors are bound to a hash of `q|mode|rerank|filters` (`INVALID_CURSOR` 422 otherwise).
- **API surface** (`GET /api/v1/search`): filters doc_type, status, needs_review, supplier (normalized substring), currency, invoice_date_from/to, total_min/max, created_from/to, batch_id, validation_rule, has_findings (open findings); `limit` default 20, max 100; `candidate_limit=500` per leg; response has `snippet` (query-term window ≤ 260 chars), `page_no`, `score_breakdown`, `total`, `next_cursor`, `reranked`, `degraded` (true when BM25 unavailable, embedding/reranker fallback or query-embed failure), `lexical_backend`.
- **Measured** (`docs/EVALUATION.md`, 36 labeled queries on the 185-doc synthetic corpus): keyword MRR 0.9350 / nDCG@10 0.9189; semantic 0.7806 / 0.7086; hybrid 0.8840 / 0.7989; hybrid+rerank 0.9167 / 0.8774. Rerank improves nDCG but costs CPU p95 ~1.39 s (1,385.53 ms wall) vs ~55 ms for hybrid; it stays off by default (`docs/BENCHMARKS.md` API p95: keyword 130.86 ms, semantic 58.16 ms, hybrid 82.56 ms).

## 10. Reconciliation & exports

- **Pair comparison** (`pipeline/reconcile.py`): 6 text fields (invoice_number, invoice_date, due_date, supplier_name, customer_name, currency) + 3 numeric (subtotal, tax, total). Numeric: tolerance `max(0.02, max(|a|,|b|) × 0.001)`; both null → match/`both_missing`, one null → mismatch/`missing`. Dates compared after normalisation (exact). Name fields use canonical supplier matching (legal suffix stripped; trigram ≥ `reconciliation_supplier_threshold` 0.85), reported as `normalized` or `fuzzy`. Other fields compare normalized alphanumeric keys (currency uppercased).
- **Line items**: greedy multiset matching — for each source row pick the unused target row with the best score `0.6 × desc_similarity + 0.4 × numeric_similarity`, eligible when `desc_similarity ≥ 0.5` or (`≥ 0.3` and all compared numerics equal); description similarity is trigram on canonical keys, numeric similarity is the fraction of compared numeric fields matching (quantity exact, others tolerance). Each pair reports per-field differences; leftovers are `unmatched_source` / `unmatched_target`.
- **Statuses**: record status `matched` (no field or line mismatch), `partial` (some matched units, i.e. `matched_units > 0`), `mismatched` (none); `score = matched_units / total_units` (fields + line-item units). Line-item status `matched` / `partial` / `mismatched` by the same rule. Only completed documents are reconcilable (409 `WRONG_STATE`); source and target must differ (422 `SAME_DOCUMENT`). Re-running the same source/target record pair replaces the prior row. After each pair or auto-match, the source document is re-validated, populating `CROSS_DOC_MISMATCH` findings.
- **Auto-match** (`POST /reconciliations/auto`): sources are spreadsheet documents (extension csv/xls/xlsx or `doc_type=spreadsheet_invoice`), targets are other completed documents. A pair qualifies when normalized invoice numbers match **or** canonical suppliers match and totals are within tolerance; score adds 2.0 (number) + 1.0 (supplier) + 1.0 (total) + 0.5 (same invoice_date); each source takes its best target (target reuse is possible; batch optional or inherited when both docs share one). Result `created`, ids and rows are returned; created_by `auto`.
- **Eval**: 30 synthetic PDF↔XLSX pairs (24 matching, 6 perturbed negatives) → precision/recall/F1/accuracy **1.0**.
- **Exports** (`POST /api/v1/export`): same filters as search; `format` `json` (nested documents → records → findings incl. confidence, evidence, warnings), `csv` (streaming, one row per record, 26 columns from `CSV_HEADERS`), `xlsx` (write-only workbook with the same columns). String cells that begin with `=`, `+`, `-`, `@` (after leading whitespace) or with tab/CR are prefixed with `'` in CSV/XLSX to neutralise spreadsheet formula injection; numeric cells are untouched.

## 11. Failures, retries & recovery

- **Celery** (`celery_app.py`): `acks_late=True`, `reject_on_worker_lost=True`, prefetch 1, default queue `doc`; soft limit = `document_timeout_s` (600 s), hard limit = `max(task_hard_time_limit_s=660, soft + 60)`; broker visibility timeout = `document_timeout_s + 300`; `SoftTimeLimitExceeded` → failed `TIMEOUT`; `ledgerlens.llm_complete` routed to the `llm` queue; beat tasks `recover_stale_claims` every 60 s (`recovery_interval_s`) and `gc_orphan_blobs` every ≥ 300 s.
- **Claiming**: `process_document` claims atomically with `UPDATE … WHERE status='queued' RETURNING id`; a second delivery is a no-op. `Job.worker` records the worker hostname; claim sets `stage=extracting_text, progress=5`.
- **Transient vs permanent**: only `OperationalError` (database) is retried. `_handle_transient_failure` releases the claim back to `queued` and increments `Job.attempt` while `attempt < max_attempts`; the task re-enqueues via `self.retry(countdown=compute_retry_delay(attempt))` — exponential base 2 s, ×2^(attempt−1), capped at `task_retry_max_s=30 s`, plus positive jitter, `max_retries=task_max_retries=2`. Exhausted → failed `INTERNAL_ERROR`; if the broker refuses the retry the document stays `queued` for the reaper or manual reprocess. All `PipelineError`s fail immediately (structured code/message, partial work rolled back on a fresh transaction); any other exception → failed `INTERNAL_ERROR` with a generic message.
- **Stale claims** (`pipeline/recovery.py`): documents stuck in `processing` with `updated_at` older than `stale_claim_timeout_s=900` (row-locked `SKIP LOCKED`) are requeued (attempt incremented, event `document.recovered`, SSE `document.progress`) while `job.attempt < max_attempts`, otherwise failed with `STALE_CLAIM` (`document.failed` event + SSE).
- **Orphan blob GC**: removes `blobs/*/*` not referenced by any `documents.storage_path` and `tmp/*.part` older than `orphan_grace_s=3600`, holding the same transaction-scoped advisory lock as upload Phase 3 so an in-flight upload's blob cannot be unlinked.
- **Events & metrics**: `document_events` audit rows for every stage/outcome (`stage.*`, `extraction.created`, `extraction.updated`, `document.completed/failed/approved/reprocess_requested/recovered/indexed`, `validation.revalidated`, `job.retry_scheduled`, `finding.resolved/ignored`); Redis pub/sub on `doc-events` feeds SSE `/api/v1/events/stream`. Prometheus `/metrics`: `ledgerlens_http_requests_total` / `_duration_seconds` (route templates), `ledgerlens_pipeline_stage_duration_seconds{stage=parse|extract|validate_persist|index}`, `ledgerlens_ocr_pages_total`, `ledgerlens_llm_calls_total` / `_request_duration_seconds`, `ledgerlens_jobs{status}` and `ledgerlens_documents{status}` gauges refreshed at scrape.

## 12. Quick reference

| Concern | File(s) |
|---|---|
| Accepted types / magic | `apps/api/ledgerlens/formats.py` |
| Upload phases, dedupe, errors | `api/routes/documents.py`, `storage.py` |
| Settings & defaults | `config.py` |
| Stage orchestration / progress | `pipeline/ingest.py`, `pipeline/tasks.py` |
| PDF text + rendering | `pipeline/pdf.py` |
| Image loading & caps | `pipeline/images.py` |
| OCR, preprocessing, pool, cache | `ai/ocr.py` |
| Spreadsheets / CSV / layout | `pipeline/tabular.py` |
| Unified content model | `pipeline/content.py`, `pipeline/persist.py` |
| Classification | `pipeline/classify.py` |
| Deterministic extraction | `pipeline/deterministic.py`, `pipeline/normalize.py` |
| LLM client / queue / schema | `ai/llm.py`, `ai/llm_tasks.py`, `ai/schema.py` |
| Prompts & evidence mapping | `ai/prompting.py`, `ai/prompts/extract_invoice.v1_{system,user}.md` |
| Fusion & auto policy | `pipeline/fuse.py` |
| Validation rules | `pipeline/validate.py` |
| Duplicate keys / hashes | `pipeline/dedupe.py`, `pipeline/validation_service.py` |
| Findings diff & review state | `pipeline/findings.py` |
| Corrections, approve, reprocess | `api/routes/extraction.py` |
| Chunking & indexing | `pipeline/indexing.py` |
| Embeddings / reranker | `ai/embeddings.py` |
| Search legs, RRF, cursors | `pipeline/search.py`, `pipeline/search_filters.py`, `api/routes/search.py` |
| Reconciliation | `pipeline/reconcile.py`, `api/routes/reconciliations.py` |
| Exports | `api/routes/exports.py` |
| Failure recovery / GC | `pipeline/recovery.py`, `celery_app.py` |
| Events / metrics | `events.py`, `observability/metrics.py` |
| Fixture & hostile matrix | `scripts/gen_fixtures.py` |

Related docs: [ARCHITECTURE.md](ARCHITECTURE.md) (system diagram & request flows) · [SCHEMA.md](SCHEMA.md) (tables & indexes) · [EVALUATION.md](EVALUATION.md) (measured accuracy/validation/reconciliation/search, ablations) · [BENCHMARKS.md](BENCHMARKS.md) (throughput/latency) · [SECURITY.md](SECURITY.md) (auth, limits, injection defenses) · [PROMPTS.md](PROMPTS.md) (prompt versions & rationale) · [specs/001-ledgerlens.md](specs/001-ledgerlens.md) (FR-1..FR-7).
