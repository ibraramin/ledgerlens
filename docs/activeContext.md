# Active Context (rolling memory)

## Current task
**P3 extraction tiers + validation engine + corrections DONE** — gate PASS (4/4: 208 tests,
smoke_formats OK, smoke_extract OK, alembic check clean at `/var/tmp/opencode/gates/gate-20261222-221723.log`),
parallel review panel R1/R2/Q1/Q2 **APPROVED** after 2 fix rounds (zero unresolved blocking
findings). **P4 search/reconcile/exports/stats/SSE next.**

## Project
- Repo: `/home/shafin/projects/ledgerlens` (main) · Brief: `docs/brief/Ai Engineer Task 1.3.pdf`
- Deadline: **2026-12-27** · North star: `docs/NORTH-STAR.md` · Spec: `docs/specs/001-ledgerlens.md`
- Master roadmap: `docs/plans/00-master-roadmap.md` · Current plan: `docs/plans/03-extraction-validation.md`
  (done) · Next plan: `docs/plans/04-data-search-reconcile.md`

## Recent decisions (latest first)
- 2026-12-22 (P3): Local LLM = host-native llama.cpp b13604 CUDA 13.5 (sha256-pinned tarballs) +
  Qwen3-4B-Instruct-2507 Q4_K_M (sha256 verified) in `~/models/ledgerlens`; `scripts/start_llm.sh`
  binds 127.0.0.1:8081 (`-ngl 99 -c 4096 -fa on --jinja -np 1`); embeddings/reranker cached via
  fastembed (`embeddinggemma-300m` 768d, `bge-reranker-base`); GPU offload measured 3114 MiB.
- 2026-12-22 (P3): LLM tier `ai/llm.py` (strict json_schema response_format, T=0, deadline-bounded
  retries clamped to remaining budget, never raises) + prompts v1 (fenced untrusted data, line refs
  `pN:Ln` → real block bbox, token-budget chunks, currency only when literally shown).
- 2026-12-22 (P3): Fusion auto policy + truth table; strict evidence-support gate rejects LLM values
  without snippet support; conflicts prefer LLM on OCR / deterministic on text layer (also for
  line-item fields); LLM cache keyed sha256|prompt|model|chunk|prompt digest; `raw_response_digest`
  (FR-2.7) persisted; deterministic fallback with `llm_fallback:*` warnings.
- 2026-12-22 (P3): Full §8 registry (18 rules, spec severity/blocks, configurable thresholds);
  findings identity-key diff (keep open / keep manual-resolved+ignored / reopen auto-resolved /
  auto-resolve stale / new key new row); `needs_review` ⇔ open blocking findings; approve requires
  zero open blocking (409 OPEN_FINDINGS); duplicates cross-document with trigram canonical supplier.
- 2026-12-22 (P3): Migration `7c1e2d3f4a5b`: `line_items`, `validation_findings.resolved_by`,
  `extraction_versions.raw_response_digest`, `invoice_records.due_date`, total index. PATCH manual
  version under row lock; reprocess new `reprocess` job/`origin=reprocess`; history returns
  versions/events/findings.
- 2026-12-22 (P2): Near-duplicate flag (dHash-v1 ≤ 8/64 + fuzzy invoice key); multi-record CSV →
  one `extraction_versions` row per record; OCR RapidOCR ONNX CPU + preprocessing + pool/cache;
  layout detection + EU/US decimals + merged-cell caps; datasets via HF rows API (seed 42).
- 2026-12-22 (P1): validation tolerances abs 0.02 / rel 0.001; tests use `ledgerlens_test` + Celery
  eager mode; text lines by y-grouping; canonical envelope.

## In progress
- None — P3 closed; compose stack and llama-server are DOWN/stopped. Working tree clean at the P3
  close commit.

## Next (in order)
1. **P4 search/reconcile/exports/stats/SSE** (`docs/plans/04-data-search-reconcile.md`) in a fresh
   session: migrations (batches, document_chunks + pgvector HNSW + pg_search BM25, reconciliations),
   fastembed embeddings (models already cached in `~/models/ledgerlens/fastembed`), hybrid search
   (BM25 + vector + RRF + rerank), auto-match reconciliations (populate `CROSS_DOC_MISMATCH`
   context), exports, stats, jobs/DLQ APIs, SSE via Redis pub/sub, page image/text endpoints.
2. P5 frontend; P6 security/reliability/perf (stale-claim recovery, orphan GC, worker-llm queue);
   P7 eval (Qwen accuracy + validation detection/FPR); P8 delivery.
3. Pending founder confirmations: north-star draft, repo name `ibraramin/ledgerlens`, walkthrough
   recording method, optional hosted backend (P8).

## Blockers / holds
- None blocking P4. Holds: no GitHub push until P8; never commit datasets/secrets/models; one plan
  per session.
- P3 residuals tracked: "Net Total" maps to subtotal (generic total skips it); deterministic
  `_to_float/_to_quantity` unbounded quantize on pathological digit strings → route via bounded
  normalize helpers in P6; CROSS_DOC_MISMATCH
  dormant until P4; LLM calls still in doc worker (concurrency 2, single-slot server); reprocess
  202 if broker enqueue fails (P6); fastembed integrity via HF hub checksums only.
- P2 residuals tracked: phase-3 upload DB-failure orphan blob (P6 GC); stale PROCESSING claim
  recovery (P6); OCR warm throughput ~2.0 pages/s at target edge.
- Smoke note: this host's firewall blocks container→host traffic, so `scripts/smoke_extract.sh`
  runs the worker with host networking via a temporary compose override; shipped compose keeps
  bridge networking through `host.docker.internal`.
