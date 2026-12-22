# Session handoff — 2026-12-22 (P2 ingestion & parsing)

## Objective (this session)
Execute Plan 2: full ingestion & parsing — RapidOCR + preprocessing, JPG/PNG/TIFF, XLSX/XLS/CSV,
multi-page/multi-record, hostile corpus + failure taxonomy, `document_pages`/`processed_cache`,
near-duplicate flag, per-page progress, into `eval/data` (gitignored) with `eval/manifest.json`;
gate it, review via parallel panel, fix findings, commit.

## Phase / plan
- Phase: **P2 ingestion & parsing — DONE** (gate PASS, parallel panel approved, committed). Next: P3.
- Plan: `docs/plans/02-ingestion-parsing.md` (done) · Spec: `docs/specs/001-ledgerlens.md` · ADR-0002/0005
- Deadline 2026-12-27 · Repo `/home/shafin/projects/ledgerlens`, branch `main` · final tip: see `git log --oneline -8`

## What shipped
- **Ingestion modules** `apps/api/ledgerlens`: `pipeline/content.py` (unified model), `pipeline/pdf.py`
  (`text.py` shim; selective OCR flag, encrypted/repaired detection, page cap, capped-DPI render,
  table hook + pdfplumber fallback), `pipeline/images.py` (JPG/PNG/TIFF frames, EXIF, per-frame +
  aggregate pixel caps), `pipeline/tabular.py` (XLSX read-only/data-only, streamed merged cells
  with caps/work budget/deadline, formula warnings, XLS via xlrd, CSV BOM/encoding/delimiter
  sniffing; flat multi-record + key/value/table layouts; EU/US decimals; ranges/cells/columns/
  records caps), `pipeline/classify.py` v0, `pipeline/ingest.py` (progress callbacks + OCR
  batching), `pipeline/dedupe.py` (dHash + fuzzy invoice key), `formats.py` (ext/mime/magic),
  `ai/ocr.py` (RapidOCR 3.10.1 bundled PP-OCRv6 models, preprocessing, persistent spawn pool
  4 workers × 2 threads, watchdog/batch timeouts, engine reset on timeout, page-hash cache with
  version + DPI bucket).
- **Pipeline/task**: format dispatch; `document_pages` rows (text_layer/ocr/sheet);
  `extraction_versions` one per record (multi-record CSV → records[]); `processed_cache`; near-dup
  detection; field truncation to DB limits; generic `INTERNAL_ERROR` message; per-page progress
  events `stage.extracting_text.progress {phase,done,total}`; TIMEOUT/caps enforcement.
- **Schema migrations**: `85f5e84277fc` (document_pages, processed_cache, documents.{sheet_count,
  ocr_pages, quality_score, metadata}), `dfdf907311e1` (documents.is_near_duplicate); alembic check clean.
- **API**: uploads accept `.pdf/.jpg/.jpeg/.png/.tif/.tiff/.xlsx/.xls/.csv` with extension allowlist
  + magic-byte checks (415/422/413), two-phase staging before commit, >255-char filename suffix
  preservation; summary adds sheet/OCR/quality/near-dup fields; detail adds `records[]`.
- **Web (minimal)**: upload accept list for all formats, sheet/OCR/records metadata, P2 screenshot script.
- **Fixtures/scripts/evidence**: `scripts/gen_fixtures.py` format matrix + 11-file hostile corpus;
  `scripts/smoke_formats.sh` (clean compose + full matrix + hostile + boundaries + duplicates);
  `scripts/bench_ingest.py`; `docs/evidence/p2/VERIFICATION.md`; `.env.example` + `Makefile` updated.
- **Datasets**: `eval/datasets/build.py` (stdlib only) + `README.md` + `eval/manifest.json`
  (375 files, 135.3 MB in gitignored `eval/data/`, seed 42, licenses/checksums/coverage; ConfBench
  CC-BY-NC eval-only).
- **Tests**: **93 passed** (65 new) — format matrix e2e incl. hostile corpus/near-dup/progress/
  truncation/orphan checks; OCR preprocessing/real degraded OCR/pool/cache/timeouts; PDF; images;
  tabular; classify; dedupe.

## Commits (this session)
- `d8ffd6b` P2 implementation
- `dc234af` P2 review fixes (round 1)
- `a18f217` docs: P2 evidence, plan close-out, changelog, spec refinements
- `9327ec7` web type + refreshed manifest timestamp
- `c194f29` round-2 fix: merged-cell work budget/deadline + OCR engine reset
- `264b9ad` docs: final gate evidence (93 tests) + round-2 fix notes
- final P2 close commit at tip (`state/` + `docs/activeContext.md` + panel section in evidence)

## Verification table (claim → evidence)
| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| Backend lint/types/tests | `bash scripts/api_checks.sh` (gate log `/var/tmp/opencode/gates/gate-20261222-202718.log`) | ruff OK; mypy OK (29 files); **93 passed** |
| Clean compose format matrix + hostile + boundaries | `bash scripts/smoke_formats.sh` (same gate log) | hostile 11/11 codes; 415/415/422 checks; 11 formats completed w/ field asserts; duplicate 200 + existing id; `SMOKE-FORMATS OK` |
| Dataset kickoff | `cd apps/api && uv run python ../../eval/datasets/build.py --subset all --inspect` (gate log) | exit 0; 100/100/100/75 files (reused by sha256), manifest 4 subsets / 375 files / 135.3 MB; coverage table printed |
| Gate wrapper | `bash scripts/gates/task-gate.sh ...` | **GATE PASSED (3/3)** → `/var/tmp/opencode/gates/gate-20261222-202718.log` |
| Web typecheck + build | `cd apps/web && npm run build` | `tsc --noEmit` clean; `✓ built in 415ms` |
| Benchmarks | `cd apps/api && uv run python ../../scripts/bench_ingest.py` (log `/var/tmp/opencode/p2-bench.log`) | OCR 8p cold 5.278s = **1.516 p/s**; warm 4.027s = **1.987 p/s** (4×2 workers, 16 CPU; earlier run 2.002); 1,000-page digital parse **1.198s** (834.6 p/s), parse+extract 1.235s |
| Screenshots (observed PASS) | `/var/tmp/opencode/shots/p2-sheet-extraction.png`, `p2-ocr-extraction.png`, `p2-multi-record.png` | XLSX view: INV-XLSX-0001 / Northwind Traders Ltd / $1,760.00 / line items / "2 sheet(s)"; OCR view: INV-2026-0042 / ACME SUPPLIES LTD / "OCR (1 page)" / $1,320.00; multi-record: "3 records" / record 1 of 3 / INV-CSV-1001 / $110.00; no layout defects |
| Holds honored | `git remote -v` empty; `git ls-files` has no `eval/data/`, `.env`, `*.gguf`, `*.onnx`; `.gitignore` covers them | verified |
| Evidence doc | `docs/evidence/p2/VERIFICATION.md` | committed, mirrors logs/bench/screenshots/panel |

## Review panel
- **Round 1 (4 lanes, `d8ffd6b`):** R1 CHANGES_REQUESTED (single-page OCR timeout; evidence source
  `text_layer` mislabel; flat-scan hijack of KV sheets; over-length fields; frame-2 pixel cap; EU
  decimals; stale-claim note; minors), R2 CHANGES_REQUESTED (raw exception leak in error_message;
  timeout bypass; merged-cell caps; minors), Q1 CHANGES_REQUESTED (FR-1.7 near-duplicate absent;
  FR-1.4 per-page progress absent), Q2 CHANGES_REQUESTED (bench numbers not committed). → fixed in
  `dc234af` + docs commits; stale-claim recovery confirmed P6-deferred (plan 06).
- **Round 2 (5 lanes, `9327ec7`):** R1 **APPROVE**, Q2 **APPROVE**, Q1 **APPROVE**, Q3 fresh
  confirmation **APPROVE**, R2 CHANGES_REQUESTED → new blocking: cumulative merged-cell work
  unbounded (5000 overlapping ranges) → fixed in `c194f29` (+ engine reset after watchdog timeout).
- **Round 3 (final tip `264b9ad`):** R2 **APPROVE**, Q4 fresh confirmation **APPROVE** — zero
  unresolved blocking findings.
- Residual non-blocking notes (tracked): upload phase-3 non-ApiError DB failure can leave an orphan
  blob (minor disk leak → P6 GC); stale PROCESSING claim recovery is P6 scope; OCR pool budget is
  wave-scaled (capped by doc deadline); naive getter may briefly see stale engine during concurrent
  reset (bounded); OCR warm throughput ≈2.0 p/s at goal edge with jitter; images materialize frames
  before OCR (bounded by caps).

## Open risks / follow-ups
- P3 seam ready: `extract_document` returns list of canonical envelopes; `validate_invoice` stubs the
  3 P1 rules; near-dup signals stored but POSSIBLE_DUPLICATE/DUPLICATE_INVOICE rules arrive in P3;
  `processed_cache` ready for LLM extraction cache; `document_pages` ready for chunking/embeddings.
- Dataset GT gaps documented (CORD/SROIE missing fields; Synth invoice_number 72%; ConfBench
  customer/total/line_items only; CC-BY-NC eval-only).
- Pending founder confirmations from P0: north-star draft, repo name `ibraramin/ledgerlens`,
  walkthrough recording method, optional hosted backend (P8).
- Compose stack is left DOWN after the gate.

## Next actions
1. Read this handoff + `state/session-state.json` + `docs/activeContext.md` +
   `docs/plans/03-extraction-validation.md` + north star; run alignment check.
2. **Start Plan 3 — extraction tiers, evidence, validation engine, corrections** in a fresh session:
   `scripts/setup_models.sh` (llama.cpp CUDA + Qwen3-4B-Instruct-2507 Q4_K_M + embeddings/reranker),
   `ai/llm.py`, prompts v1 + schema + injection defenses, deterministic extractor upgrade, fusion,
   full §8 validation registry (incl. DUPLICATE_INVOICE/POSSIBLE_DUPLICATE using stored signals),
   corrections/versions/audit, revalidate/reprocess/approve, tests (LLM mocked + injection).
3. Then P4 (search/reconcile/exports/stats/SSE), P5 (frontend), P6 (security/reliability/perf incl.
   stale-claim recovery + orphan GC), P7 (eval), P8 (delivery).

## Uncommitted files
- none (after the final P2 close commit)

## Screenshots / artifacts
- `/var/tmp/opencode/shots/p2-sheet-extraction.png` — XLSX 2-sheet extraction (observed PASS)
- `/var/tmp/opencode/shots/p2-ocr-extraction.png` — OCR image extraction with "OCR (1 page)" (PASS)
- `/var/tmp/opencode/shots/p2-multi-record.png` — multi-record CSV "3 records" indicator (PASS)
- Gate log `/var/tmp/opencode/gates/gate-20261222-202718.log`; bench `/var/tmp/opencode/p2-bench.log`
- `docs/evidence/p2/VERIFICATION.md`; `eval/manifest.json` (raw data gitignored under `eval/data/`)

## Next session signposts
- Branch/tip: `main` at the P2 close commit (see `git log --oneline -8`)
- State: `state/session-state.json` · Handoff: `state/handoff/latest.md` · Context: `docs/activeContext.md`
- Plan next: `docs/plans/03-extraction-validation.md` · Spec: `docs/specs/001-ledgerlens.md` · ADRs: `docs/adr/`
- Evidence: `docs/evidence/p2/VERIFICATION.md`, `/var/tmp/opencode/gates/gate-20261222-202718.log`,
  `/var/tmp/opencode/p2-bench.log`, `/var/tmp/opencode/shots/p2-*.png`
- First action: begin Plan 3 (extraction tiers + validation + corrections) in a fresh session.
- Holds: don't push GitHub before P8; never commit datasets/secrets/models; one plan per session.
