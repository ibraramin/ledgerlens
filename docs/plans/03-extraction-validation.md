# Plan 3 — Extraction tiers, evidence, validation engine, corrections

- **Owner:** orchestrator · **Status:** DONE (2026-12-22; gate PASS, panel round 2 APPROVE) · **Est:** 5–6 h
- **North-star link:** brief Tasks 2 + 3 — structured extraction without invented values; validation
  for missing fields, numeric errors, duplicates, cross-field consistency; manual-review flags.
- **Spec refs:** FR-2, FR-3, §7 canonical envelope, §8 rules, §15 AI stack.

## Scope
- `scripts/setup_models.sh`: idempotent download of llama.cpp CUDA release, Qwen3-4B-Instruct-2507
  Q4_K_M GGUF, embeddinggemma-300m (+ bge-small fallback), reranker; checksum; model dir outside git.
- `ai/llm.py`: OpenAI-compatible client for llama-server (timeouts, retries, JSON-schema
  `response_format`, `--jinja`, T=0); health probe; graceful “unavailable”.
- Prompts v1 in `ai/prompts/` (`extract_invoice.v1.md` + JSON schema module); prompt builder with
  untrusted-data delimiters + line references; token-budget chunking; page→line→bbox mapping.
- Deterministic extractor upgrade: label-anchored fields (invoice #, dates, supplier/customer via
  Bill From/To heuristics, currency, subtotal/tax/total, totals-in-words cross-check), line items
  from layout/table (columns via x-coords) + OCR-row regexes; confidence rules + evidence bboxes.
- Fusion (`pipeline/fuse.py`): auto policy per §5 spec; conflict handling; source trail; LLM null
  never erases confident deterministic; per-field confidence; warnings.
- LLM cache in `processed_cache` keyed by (sha256, prompt_version, model, page range).
- Validation engine final: all §8 rules in registry with severities/`blocks_auto_approval`/
  messages/expected-actual; duplicate detection (trigram + normalized keys) incl. DUPLICATE_INVOICE,
  POSSIBLE_DUPLICATE, DUPLICATE_LINE_ITEM; findings persistence + diff/keep-resolved semantics.
- Corrections: `PATCH /documents/{id}/extraction` → new `extraction_versions` version, invoice_records/
  line_items update, re-validation, audit events; `POST /documents/{id}/revalidate`;
  `POST /documents/{id}/reprocess`; `POST /documents/{id}/approve`; `GET /documents/{id}/history`.
- Tests: extractor unit (label variants, OCR noise, currency symbols, date formats); fusion truth
  table; every rule (fire + pass + tolerance edges); duplicate logic; corrections versioning;
  prompt-injection docs (no instruction following, valid JSON); LLM mocked + live smoke target.

## DoD
`task-gate.sh`: backend `ruff + mypy + pytest -q` incl. LLM-mocked pipeline tests and injection
tests; `scripts/smoke_extract.sh` (compose + lm studio host llama-server): digital fixture →
deterministic; scanned fixture → LLM/hybrid with evidence; correction round-trip; assert fields +
evidence bbox + findings. Expected exit 0. Record extraction latency (digital vs scanned) evidence.

## Acceptance
- Deterministic-only path never crashes without LLM; with LLM, scanned docs extract header fields
  + line items with evidence pointing to real page/bbox; nulls stay null.
- All §8 rules implemented + tested; needs_review derives strictly from open blocking findings.
- Version history correct: AI v1 → manual v2 → revalidate; audit events complete; reprocess new job.

## Refinements (as built)

- Prompt v1 is split into `ai/prompts/extract_invoice.v1_system.md` + `_user.md` (same versioned
  `extract-invoice-v1` identifier); the system prompt carries the untrusted-data rules and currency
  is only filled when a code/symbol appears (never inferred).
- LLM evidence gate is strict: a non-null LLM value is accepted only when a cited line resolves to a
  real page/bbox **and** the snippet supports the value (type-aware: parsed date candidates, numeric
  tokens within tolerance, currency code/symbol, compact substring or difflib ≥ 0.85 for strings
  ≥ 8 chars); otherwise the value is rejected and a warning recorded. `document_type` without a
  resolvable citation is accepted only as a low-confidence classification hint (0.6).
- Fusion source preference also covers both-present line-item fields on agreeing rows (text layer →
  deterministic, OCR → LLM), with `conflict:line_items.N.field` warnings and `meta.differences`.
- LLM calls receive an absolute deadline (min of `LL_LLM_TOTAL_BUDGET_S` and the document deadline);
  the provider clamps every attempt timeout to the remaining budget and suppresses retries when
  < 0.5 s remains. `raw_response_digest` (sha256 of raw LLM response(s), cache-reproducible) is
  persisted on `extraction_versions` (FR-2.7); deterministic/manual versions leave it null.
- Deterministic v1 also handles `Sub Total` / `Sub  Total` / `Sub-Total` without hijacking total,
  English cents phrases with tens (`… and twenty five cents`), and keeps amount-only rows in source
  order.
- `PATCH` serializes concurrent corrections with a row lock; oversized numeric input is rejected as
  422 (`to_money`/`to_quantity` bound magnitude before quantize). Migration `7c1e2d3f4a5b` adds
  `line_items`, `validation_findings.resolved_by`, `invoice_records.due_date`,
  `extraction_versions.raw_response_digest`, `ix_invoice_records_total`.
- `CROSS_DOC_MISMATCH` is implemented in the registry and tested; its context is populated by the
  reconciliation API in Plan 4. `NO_EXTRACTION` short-circuits field rules for non-invoice documents.
- `scripts/smoke_extract.sh` starts/stops the host llama-server itself. On hosts whose firewall blocks
  container → host traffic (this dev box), it runs the worker with host networking via a temporary
  compose override; the shipped compose stack keeps bridge networking via `host.docker.internal`.
