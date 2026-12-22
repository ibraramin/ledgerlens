# Session handoff — 2026-12-22 (P3 extraction tiers, validation engine, corrections)

## Objective (this session)
Execute Plan 3: Tier-A deterministic v1 + Tier-B local Qwen3-4B via llama.cpp (model setup, prompts
v1 + injection defenses, fusion with strict evidence gate, LLM cache), full §8 validation registry
with duplicate rules + findings diff/keep-resolved, corrections/revalidate/reprocess/approve/history/
finding-resolve APIs, `line_items` migration — gate it, review via parallel panel, fix findings, commit.

## Phase / plan
- Phase: **P3 extraction tiers + validation + corrections — DONE** (gate PASS 4/4, parallel panel
  R1/R2/Q1/Q2 APPROVED after 2 fix rounds, committed). Next: **P4**.
- Plan: `docs/plans/03-extraction-validation.md` (done, refinements appended) · Spec:
  `docs/specs/001-ledgerlens.md` §7/§8 (+ Plan 3 refinement block) · ADR-0002
- Deadline 2026-12-27 · Repo `/home/shafin/projects/ledgerlens`, branch `main` · final tip: see
  `git log --oneline -7`

## What shipped
- **Models / local LLM serving:** `scripts/setup_models.sh` (idempotent; llama.cpp `b13604` CUDA
  13.5 prebuilt + cudart, tarball sha256 pinned; Qwen3-4B-Instruct-2507 Q4_K_M GGUF sha256
  `3605803b…e597`; fastembed `google/embeddinggemma-300m` + `BAAI/bge-reranker-base`; everything in
  `~/models/ledgerlens`, gitignored), `scripts/download_models.py`, `scripts/start_llm.sh`
  (start/stop, loopback bind, `-ngl 99 -c 4096 -fa on --jinja -np 1`, CUDA libs on LD_LIBRARY_PATH).
  GPU offload confirmed (`nvidia-smi`: 3114 MiB used by llama-server).
- **LLM layer:** `ai/llm.py` (OpenAI-compatible provider, strict `response_format` json_schema, T=0,
  health probe, deadline-bounded retries clamped to ≤ remaining budget, in-process lock, never
  raises across the boundary; Tier-C = provider Protocol), `ai/schema.py` (grammar schema with all
  properties required/nullable + defensive canonicalization: type/format re-validation, caps,
  magnitude-bounded numeric coercion), `ai/prompting.py` (untrusted-data fences + sanitization,
  `pN:Ln` line refs → smallest containing block bbox or union of OCR column blocks, token-budget
  chunking, line_map limited to shown lines, evidence resolution), prompts
  `ai/prompts/extract_invoice.v1_{system,user}.md` (currency never inferred).
- **Deterministic v1** (`pipeline/deterministic.py`): label variants (Bill/Document/Receipt No,
  Bill Date, Payment Due, issued by, invoice to), due date, tax id, address under Bill From/To or
  explicit `<who> address` (hint-gated), `@` rows + optional tax %, receipt amount-only rows in
  source order, totals-in-words cross-check (units/tens/scales + word or digit cents), Sub Total
  safety, evidence only when a real block resolves.
- **Fusion** (`pipeline/fuse.py`): auto policy (OCR share ≥ 0.5, core coverage < 4/5, no line items,
  inconsistent items, ambiguous doc type, mode always/never; spreadsheets always deterministic),
  truth-table merge (agree/boost; LLM null never erases; det null + supported LLM accepted −0.05;
  conflict prefers LLM for OCR / deterministic for text layer; same policy for both-present
  line-item fields), strict evidence-support gate (type-aware snippet support; unsupported value
  rejected), `via`/`line` source trail, LLM cache in `processed_cache` keyed
  `sha256(sha|prompt_version|model|chunk|chunk prompt digest)`, `llm_fallback:*` on failure.
- **Validation registry** (`pipeline/validate.py`): all 18 §8 rules with spec severity /
  `blocks_auto_approval`, configurable thresholds; NO_EXTRACTION short-circuit; duplicate rules
  (cross-document DUPLICATE_INVOICE incl. trigram ≥ 0.85 canonical supplier; POSSIBLE_DUPLICATE
  key or near-dup flag; DUPLICATE_FILE only when duplicate_of set; DUPLICATE_LINE_ITEM within
  record); CROSS_DOC_MISMATCH implemented (context from P4).
- **Findings/versions:** `pipeline/findings.py` (identity-key diff: keep open, keep manual-resolved/
  ignored, reopen auto-resolved, auto-resolve no-longer-firing, new key → new row),
  `pipeline/validation_service.py` (duplicate candidates, near-dup detail, revalidate_document),
  `pipeline/persist.py`, `needs_review` ⇔ open blocking findings.
- **Schema migration `7c1e2d3f4a5b`:** `line_items` table, `validation_findings.resolved_by`,
  `extraction_versions.raw_response_digest`, `invoice_records.due_date`, `ix_invoice_records_total`.
- **APIs** (`api/routes/extraction.py`, `api/views.py`, schemas): `PATCH /documents/{id}/extraction`
  (new manual version under row lock, record + line items update, confidence 1.0 / evidence
  `{"source":"manual"}`, revalidation, audit), `POST …/revalidate`, `POST …/reprocess` (new
  `reprocess` job, origin `reprocess`), `POST …/approve` (409 `OPEN_FINDINGS` while blocking open),
  `GET …/history` (versions + events + findings incl. resolved/ignored), `POST
  …/findings/{fid}/resolve` (resolve|ignore + required note). Extraction/history payloads expose
  `raw_response_digest`.
- **Config/compose:** `.env.example` documents `LL_EXTRACTION_MODE`, `LL_LLM_*`, validation
  thresholds; compose passes LLM env to the worker with `host.docker.internal:host-gateway`.
- **Smoke/tests:** `scripts/smoke_extract.sh` (clean compose + host llama-server: digital →
  deterministic; correction round-trip; scanned → hybrid with `via=llm` bbox evidence + duplicate
  rule; live prompt-injection doc; latency log), `scripts/alembic_check.sh`, Makefile targets
  (`models`, `llm-start`, `llm-stop`, `smoke-extract`, gate updated).
- **Tests:** **208 passed** (+115): `test_llm.py` 29, `test_prompting.py` 11, `test_fuse.py` 20,
  `test_deterministic.py` 19 (+15), `test_validate.py` 26 (+21), `test_dedupe.py` 5 (+2),
  `test_corrections_api.py` 17.

## Commits (this session)
- `0397bdf` P3 T1–T2: model setup + LLM provider + prompts v1 + schema + tests
- `37b17d0` P3 T3–T4: deterministic v1 + fusion + §8 registry + findings diff + migration
- `5e50405` P3 T5: correction/revalidate/reprocess/approve/history/resolve APIs + smoke + compose
- `55990cd` P3 review round-1 fixes (R1×4, R2×2, Q1×1 blocking + non-blocking)
- `53aeed1` P3 review round-2 fix (digit-form cents)
- final docs/state close commit at tip

## Verification table (claim → evidence)
| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| Backend lint/types/tests | `bash scripts/api_checks.sh` (gate log `/var/tmp/opencode/gates/gate-20261222-221723.log`) | ruff All checks passed; mypy OK (39 files); **208 passed** in 19.0 s |
| Clean compose format matrix + hostile + duplicates | `bash scripts/smoke_formats.sh` (same log) | hostile 11/11 codes; boundary checks OK; 11 formats OK; scanned fixture flags DUPLICATE_INVOICE vs digital; `SMOKE-FORMATS OK` |
| Live extraction smoke (compose + host llama-server) | `bash scripts/smoke_extract.sh` (same log; console `/var/tmp/opencode/p3-smoke-extract.log`) | digital deterministic + bbox evidence + 0 findings; correction round-trip v1→v2 manual (TOTAL_MISMATCH open, revalidate kept_open) → v3 resolved → approve → history `[1,2,3]`; scanned hybrid (qwen3-4b-instruct-2507, prompt v1, digest 64 hex, `via=llm` ocr bbox in 0–1, DUPLICATE_INVOICE→digital); injection doc keeps real values (no EVIL CORP/999999 in data) → `SMOKE-EXTRACT OK` |
| Extraction latency evidence | `/var/tmp/opencode/p3-extract-latency.log` (latest run 16:19:33Z) | digital processing **390 ms** (wall 2,226 ms); scanned processing **17,493 ms** = OCR ≈2 s + Qwen GPU LLM **13,939 ms** (wall 17,552 ms); earlier runs 188–210 ms / 16,091–16,220 ms |
| Model setup | `bash scripts/setup_models.sh --all` (log `/var/tmp/opencode/p3-setup-models.log`) | llama.cpp b13604 CUDA 13.5 + cudart extracted, GGUF sha256 verified (2.50 GB), embeddinggemma-300m 768d + bge-reranker-base OK → `MODELS OK`; GPU offload 3114 MiB |
| Alembic | `bash scripts/alembic_check.sh` (gate log) | `alembic upgrade head` applies `7c1e2d3f4a5b`; `alembic check` → `No new upgrade operations detected.` |
| Gate wrapper | `bash scripts/gates/task-gate.sh …` | **GATE PASSED (4/4)** → `/var/tmp/opencode/gates/gate-20261222-221723.log` |
| Holds honored | `git remote -v` empty; `git ls-files` has no `eval/data/`, `.env`, `*.gguf`, `*.onnx`, model dirs | verified |
| Evidence doc | `docs/evidence/p3/VERIFICATION.md` | committed, mirrors logs/latency/panel; no UI change in P3 |

## Review panel
- **Round 1 (tip `5e50405`, 4 lanes):** R1 CHANGES_REQUESTED — 4 blocking (Sub Total hijacked
  total; word-cents missing tens; equivalent line-item both-present LLM overwrite on text layer;
  unsupported LLM values accepted); R2 CHANGES_REQUESTED — 2 blocking (retry×timeout exceeds
  LLM/document budget; Decimal.quantize crash on huge numbers → 500 / lost fallback);
  Q1 CHANGES_REQUESTED — FR-2.7 raw-response digest missing; Q2 APPROVED (doc corrections).
  → fixed in `55990cd`.
- **Round 2:** R2 **APPROVED**, Q1 **APPROVED**, R1 CHANGES_REQUESTED (regression: `"and 50 cents"`
  parsed as 50.00) → fixed in `53aeed1`, R1 re-confirmed **APPROVED**. Zero unresolved blocking
  findings; Q2 APPROVED. Fresh confirmation lanes at the final close commit (tip `53972ce`,
  docs-only after code tip `53aeed1`): R3 reviewer **APPROVED**, Q3 requirements-reviewer
  **APPROVED** — zero blocking findings.
- Residual non-blocking notes (tracked): "Net Total" maps to subtotal + generic total skips it;
  CROSS_DOC_MISMATCH dormant until P4; LLM requests run in doc worker (concurrency 2) against
  single-slot server — dedicated llm queue in P4/P6; reprocess 202 even if broker enqueue fails
  (P6 recovery); fastembed integrity via HF hub checksums only; deterministic `_to_float`/
  `_to_quantity` still quantize unbounded digit strings (boundary catches → INTERNAL_ERROR; route
  through bounded normalize helpers in P6).

## Open risks / follow-ups
- Qwen3-4B Q4 accuracy on real degraded scans measured in P7 (P3 smoke is a clean synthetic scan).
- P4 seam ready: `CROSS_DOC_MISMATCH` context hook in `ValidationContext.reconciliation_mismatches`;
  `invoice_records` (supplier/number norm, date, due_date, total index) + `line_items` persisted;
  `document_pages` ready for chunking; fastembed models + reranker already cached locally.
- P3 residuals listed above; P2 residuals (orphan blob GC, stale claim recovery, OCR throughput edge)
  remain in P6.
- Pending founder confirmations: north-star draft, repo name `ibraramin/ledgerlens`, walkthrough
  recording method, optional hosted backend (P8).
- Compose stack is left DOWN; llama-server is stopped after the gate.

## Next actions
1. Read this handoff + `state/session-state.json` + `docs/activeContext.md` +
   `docs/plans/04-data-search-reconcile.md` + north star; run alignment check.
2. **Start Plan 4 — data/search/reconcile/exports/stats/SSE** in a fresh session: migrations
   (batches, document_chunks + pgvector HNSW + pg_search BM25, reconciliations), fastembed
   embeddings, hybrid search (RRF + rerank), reconciliations (auto-match populates
   CROSS_DOC_MISMATCH), exports, stats, jobs/DLQ APIs, SSE stream, page image/text endpoints,
   batches; gate + panel.
3. Then P5 (frontend), P6 (security/reliability/perf), P7 (eval incl. Qwen accuracy), P8 (delivery).

## Uncommitted files
- none (after the final P3 close commit)

## Screenshots / artifacts
- No UI change in P3 (screenshot gate not triggered).
- Gate log `/var/tmp/opencode/gates/gate-20261222-221723.log`; extract smoke
  `/var/tmp/opencode/p3-smoke-extract.log`; latency `/var/tmp/opencode/p3-extract-latency.log`;
  model setup `/var/tmp/opencode/p3-setup-models.log`; evidence `docs/evidence/p3/VERIFICATION.md`.

## Next session signposts
- Branch/tip: `main` at the P3 close commit (see `git log --oneline -8`)
- State: `state/session-state.json` · Handoff: `state/handoff/latest.md` · Context: `docs/activeContext.md`
- Plan next: `docs/plans/04-data-search-reconcile.md` · Spec: `docs/specs/001-ledgerlens.md` · ADRs: `docs/adr/`
- Evidence: `docs/evidence/p3/VERIFICATION.md`, `/var/tmp/opencode/gates/gate-20261222-221723.log`,
  `/var/tmp/opencode/p3-smoke-extract.log`, `/var/tmp/opencode/p3-extract-latency.log`
- First action: begin Plan 4 (search + reconcile + exports + stats + SSE) in a fresh session.
- Holds: don't push GitHub before P8; never commit datasets/secrets/models; one plan per session.
