# Session handoff — 2026-12-22 (P1 walking skeleton)

## Objective (this session)
Execute Plan 1: ship the thin end-to-end walking skeleton (PDF upload → queue → extract →
validate → API → minimal UI), gate it, review it via the parallel panel, and commit.

## Phase / plan
Phase: **P1 walking skeleton — DONE** (gate PASS, review panel approved, committed). Next: P2.
Deadline 2026-12-27. Repo `/home/shafin/projects/ledgerlens`, branch `main`.

## What shipped
- **Backend** `apps/api`: FastAPI + Celery/Redis + SQLAlchemy 2/Alembic (migration `2eb8b36c02af`:
  documents, jobs, document_events, extraction_versions, invoice_records, validation_findings).
- **Pipeline v0 (digital PDF)**: PyMuPDF gap-aware line reconstruction + blocks w/ normalized bbox →
  deterministic label-anchored extractor (invoice #, date, supplier, customer, currency, subtotal,
  tax, total, line items; confidence + evidence; unlabeled → null) → validation (`MISSING_REQUIRED_FIELD`,
  `TOTAL_MISMATCH`, `CURRENCY_MISSING`) → Celery task with atomic claim, stage events, job rows,
  error codes (`UNREADABLE_PDF`, `ENCRYPTED_PDF`, `NO_TEXT_FOUND`, `INTERNAL_ERROR`).
- **API**: upload (multi-file, 202 new / 200 duplicate with `duplicate_of`), list, detail, status,
  file, health, ready; `{error:{code,message,details,request_id}}` envelope incl. generic 500;
  request-id middleware; magic-byte/size/empty checks.
- **Web** `apps/web`: Vite + React + TS minimal UI (upload, list, detail, findings, polling);
  Playwright screenshot script (`scripts/screenshot-p1.mjs`, PNGs under `/var/tmp/opencode/shots/`).
- **Deploy**: `deploy/docker-compose.yml` (pinned `paradedb/paradedb:0.28.3-pg19`, redis 7, api,
  worker, web/nginx; 127.0.0.1 ports; `POSTGRES_PASSWORD` via `deploy/.env`), Dockerfiles
  (`uv sync --locked`), nginx (security headers + JSON 413), `.env.example`, `Makefile`.
- **Scripts/tests**: `scripts/{gen_fixtures,smoke,clean_smoke,api_checks}.sh`, `scripts/gates/task-gate.sh`;
  fixtures `sample_invoice.pdf`, `incomplete_slip.pdf`; **28 backend tests**; ruff + mypy clean.

## Commits
- **Commits:** `9504e7d` P1 walking skeleton; `d459856` P1 review fixes; final P1 docs/nginx-nit
  commit at tip (see `git log --oneline -3`).

## Verification table (claim → evidence)
| Claim | Evidence (command / artifact) | Observed result |
|---|---|---|
| Backend lint/types/tests green | `bash scripts/api_checks.sh` (final gate log `gate-20261222-192236.log`) | ruff OK; mypy OK (19 files); **28 passed** |
| Clean-volume compose up + smoke | `bash scripts/clean_smoke.sh` (same final gate log) | fresh doc id `1dba8cd3-…`; corrupt PDF → `UNREADABLE_PDF`; processed in <1 s; duplicate_of + 415 checks pass; `CLEAN-SMOKE OK` |
| Web typecheck + build | `cd apps/web && npm ci && npm run build` | `tsc --noEmit` clean; `✓ built in 548ms` |
| Gate wrapper | `bash scripts/gates/task-gate.sh "bash scripts/clean_smoke.sh" "bash scripts/api_checks.sh" "cd apps/web && npm ci && npm run build"` | **GATE PASSED (3/3)**, log `/var/tmp/opencode/gates/gate-20261222-192236.log` (pre-nginx-nit run: `gate-20261222-192015.log`) |
| Screenshot — extraction view | `/var/tmp/opencode/shots/p1-walking-skeleton.png` | observed PASS: INV-2026-0042, ACME SUPPLIES LTD, $1,320.00, Widget A/B, completed badge |
| Screenshot — findings view | `/var/tmp/opencode/shots/p1-findings.png` | observed PASS: incomplete_slip.pdf, amber needs review, Validation findings (4) incl. MISSING_REQUIRED_FIELD × 4 |
| Holds honored | `git remote -v` empty; session folder only has brief PDF; `.gitignore` covers secrets/models/datasets | verified (Q1 round 1 + evidence doc) |
| Evidence doc | `docs/evidence/p1/VERIFICATION.md` | present, mirrors gate/screenshot observations |

## Review panel
- **Round 1:** R1 (correctness) **BLOCKED** → all fixed; R2 (contract/security) **CHANGES_REQUESTED**
  → all fixed; Q1 (scope/verbatim) **APPROVE** (minor: `duplicate_of` naming → fixed; `finalize_document`
  inlined, internal); Q2 (acceptance/evidence) **CHANGES_REQUESTED** → all fixed (clean-state smoke
  script, events assert, strict corrupt code, 413, findings screenshot, evidence doc).
- **Round 2:** R1 **APPROVE**, R2 **APPROVE**, Q2 **APPROVE**, fresh Q3 confirmation **APPROVE** —
  all previous blocking/major findings verified fixed; zero unresolved blocking findings.
  Residual minor notes (accepted / tracked): float at JSON edge for `total` after Decimal
  quantization (JSON numbers); nginx 413 body has `request_id:null` (proxy-level); `GET` on the
  original document keeps `duplicate_of:null` (only duplicate responses carry it); stale
  `PROCESSING` claim recovery deferred to P6 reliability (noted in plan 06); nginx `/assets`
  header inheritance fixed post-review; R1's `finalize_document` inlining is internal only.

## Open risks / follow-ups
- P2 seam ready: `pipeline/text.py` returns `PageContent`; OCR falls in before deterministic extraction;
  `documents.error_code` taxonomy ready; `invoice_records`/`extraction_versions` generalise to more formats.
- `finalize_document` was inlined into `process_document` (no behaviour change).
- Pinned DB image is Postgres 19 (ADR-0001/0003 updated).
- Pending founder confirmations from P0: north-star draft, public repo name `ibraramin/ledgerlens`,
  walkthrough recording method, optional hosted backend (P8).
- Compose stack is left DOWN after the gate.

## Next actions
1. Read this handoff + `state/session-state.json` + `docs/activeContext.md` + `docs/plans/02-ingestion-parsing.md` + north star; run alignment check.
2. **Start Plan 2 — ingestion & parsing** (fresh session): RapidOCR ONNX CPU path + preprocessing;
   JPG/PNG/TIFF; XLSX/XLS/CSV; multi-page; corrupt/hostile corpus; page-parallel; **dataset download kickoff**
   (CORD-v2, SROIE, InvoiceOCR-Synth, ConfBench subsets per ADR-0005).
3. Then P3 (LLM + validation + corrections), P4 (search/reconcile), P5 (frontend), P6 (security/perf),
   P7 (eval/benchmarks), P8 (delivery).

## Next session signposts
- Branch/tip: `main` at the P1 finalisation commit (see `git log --oneline -3`)
- State: `state/session-state.json` · Handoff: `state/handoff/latest.md` · Context: `docs/activeContext.md`
- Plan next: `docs/plans/02-ingestion-parsing.md` · Spec: `docs/specs/001-ledgerlens.md` · ADRs: `docs/adr/`
- Evidence: `docs/evidence/p1/VERIFICATION.md`, `/var/tmp/opencode/gates/gate-20261222-192236.log`,
  `/var/tmp/opencode/shots/p1-walking-skeleton.png`, `/var/tmp/opencode/shots/p1-findings.png`
- First action: begin Plan 2 (ingestion/parsing + dataset kickoff) in a fresh session.
- Holds: don't push GitHub before P8; never commit datasets/secrets/models; one plan per session.
