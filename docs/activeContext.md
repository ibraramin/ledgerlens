# Active Context (rolling memory)

## Current task
**P2 ingestion & parsing DONE** — gate PASS (93 tests, smoke formats OK, dataset inspect OK), parallel
review panel approved at final tip `264b9ad` (R2 + fresh Q4 APPROVE; zero unresolved blocking
findings). **P3 extraction tiers + validation engine next.**

## Project
- Repo: `/home/shafin/projects/ledgerlens` (main) · Brief: `docs/brief/Ai Engineer Task 1.3.pdf`
- Deadline: **2026-12-27** · North star: `docs/NORTH-STAR.md` · Spec: `docs/specs/001-ledgerlens.md`
- Master roadmap: `docs/plans/00-master-roadmap.md` · Current plan: `docs/plans/02-ingestion-parsing.md`
  (done) · Next plan: `docs/plans/03-extraction-validation.md`

## Recent decisions (latest first)
- 2026-12-22 (P2): Near-duplicate flag (`documents.is_near_duplicate`, migration `dfdf907311e1`):
  perceptual dHash-v1 ≤ 8/64 bits on first image/scan page + fuzzy invoice key (same supplier +
  invoice number, or same supplier + date + total within 0.02/0.1%).
- 2026-12-22 (P2): Multi-record flat spreadsheets = one `extraction_versions` row per record
  (sequential versions, all current); detail mirrors record 0 top-level + `records[]`; sheets
  persisted as `document_pages` rows `source="sheet"` (blocks = rows).
- 2026-12-22 (P2): OCR = RapidOCR 3.10.1 ONNX CPU (bundled PP-OCRv6 models), preprocessing
  (upscale ≤2x, projection-profile deskew, conditional denoise), persistent spawn pool (4×2),
  watchdog in-process timeout + pool batch budget, page-hash cache in `processed_cache` (key
  includes engine/pipeline version, preprocess params, DPI bucket); engine reset after timeout.
- 2026-12-22 (P2): Layout detection earliest-anchor (flat vs key-value/table); colon labels = KV;
  label-row/value-row pairing; EU/US decimals normalized; merged-cell XML streamed with caps +
  cumulative work budget; formulas never executed (uncached formulas warned).
- 2026-12-22 (P2): Per-page progress events `stage.extracting_text.progress {phase,done,total}`
  (text/ocr/sheets), progress buckets ≤43 commits/doc; error messages generic (no exception text);
  two-phase upload validation (all files staged+magic-checked before blob commit).
- 2026-12-22 (P2): Datasets downloaded via HF datasets-server rows API into gitignored `eval/data/`
  (135.3 MB); manifest `eval/manifest.json` (seed 42; CORD 100, SROIE 100, Synth 100, ConfBench
  25×3; CC-BY-NC eval-only for ConfBench; GT coverage recorded).
- 2026-12-22 (P1): validation tolerances abs 0.02 / rel 0.001; text lines reconstructed by
  y-grouping with gap-aware spaces; tests use `ledgerlens_test` DB + Celery eager mode.

## In progress
- None — P2 closed; compose stack left DOWN. Working tree clean at `264b9ad`.

## Next (in order)
1. **P3 extraction tiers + validation** (`docs/plans/03-extraction-validation.md`) in a fresh
   session: `scripts/setup_models.sh` (llama.cpp CUDA + Qwen3-4B-Instruct-2507 Q4_K_M, embeddings,
   reranker), `ai/llm.py`, prompts v1 + injection defenses, deterministic extractor upgrade,
   fusion, full §8 validation registry (incl. duplicate rules via stored near-dup signals),
   corrections/versions/audit, reprocess, tests incl. LLM-mocked + injection.
2. P4 search/reconcile/exports/stats/SSE; P5 frontend; P6 security/reliability/perf (incl.
   stale-claim recovery + orphan blob GC); P7 eval/benchmarks; P8 delivery.
3. Pending founder confirmations from P0: north-star draft, repo name `ibraramin/ledgerlens`,
   walkthrough recording method, optional hosted backend (P8).

## Blockers / holds
- None blocking P3. Holds: no GitHub push until P8; never commit datasets/secrets/models;
  one plan per session.
- P2 residuals tracked: phase-3 upload DB-failure orphan blob (minor; P6 GC); stale PROCESSING
  claim recovery (P6, plan 06); OCR warm throughput ~2.0 pages/s at target edge.
