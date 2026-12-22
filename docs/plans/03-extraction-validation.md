# Plan 3 — Extraction tiers, evidence, validation engine, corrections

- **Owner:** orchestrator · **Status:** draft (refine at session start) · **Est:** 5–6 h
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
