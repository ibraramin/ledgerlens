# Master Roadmap — LedgerLens (5-day sprint)

- **Owner:** orchestrator · **Status:** awaiting founder go-ahead
- **Deadline:** 2026-12-27 (5 days from 2026-12-22) · full-time priority
- **Spec:** `docs/specs/001-ledgerlens.md` · **North star:** `docs/NORTH-STAR.md`

## Timeline (realistic, buffer at end)

| Phase | Plan | When | Est. | Outcome |
|---|---|---|---|---|
| P0 | planning | Dec 22 (done this session) | — | North star, spec, ADRs, roadmap, repo, state |
| P1 | `01-walking-skeleton.md` | Dec 22 evening | 3–4 h | Thin end-to-end vertical slice: upload → queue → PDF text → naive extract → validate → API → minimal UI → tests; Docker Compose; committed |
| P2 | `02-ingestion-parsing.md` | Dec 23 AM | 4–5 h | Full ingestion + parsing: all formats, OCR path + preprocessing, spreadsheets/CSV, multi-page, corrupt/hostile corpus, dedupe, page-parallel; **dataset download/verify kicked off** |
| P3 | `03-extraction-validation.md` | Dec 23 PM | 5–6 h | Local LLM setup (llama.cpp + Qwen3-4B), tiered extraction + fusion + evidence/bboxes, full validation rule registry, duplicates, corrections/versions/audit, reprocess |
| P4 | `04-data-search-reconcile.md` | Dec 24 AM | 4–5 h | Full schema migrations, embeddings + hybrid search (BM25 + pgvector + RRF + rerank), reconcile PDF↔PDF/Excel, exports, stats, jobs/DLQ API |
| P5 | `05-frontend.md` | Dec 24 PM – Dec 25 AM | 8–10 h | Full product UI: dashboard, upload/SSE, documents, detail w/ PDF.js + bbox evidence overlay + editing, review queue, search, reconcile, jobs, settings, demo snapshot mode; Playwright + screenshots |
| P6 | `06-security-reliability-perf.md` | Dec 25 PM | 4–5 h | Auth/JWT/tokens, rate limits, upload hardening, prompt-injection tests, retries/timeouts, observability/metrics, load/perf tuning with measured numbers |
| P7 | `07-evaluation-benchmarks.md` | Dec 26 | 7–8 h | Public dataset adapters + synthetic corpus incl. degraded + PDF↔Excel pairs + 1000-page stress; eval harness; metrics/ablations/charts; EVALUATION.md + BENCHMARKS.md |
| P8 | `08-delivery.md` | Dec 27 | 5–6 h | README/diagrams/schema docs, AI disclosure/prompts docs, walkthrough video script + recording, GitHub public repo + Pages demo, final panels, submission checklist |

**Cut lines (in order, if time slips):** reranker → hide; natural-language query planner → already stretch;
reconcile auto-match → keep manual pair; analytics charts → keep KPI cards; demo snapshot search → keep
fixture browsing. **Never cut:** all 9 deliverables, test suites, evaluation metrics, walkthrough,
security basics (auth, upload validation, injection tests), final review panels.

## Per-phase gate (every phase, no exceptions)

1. Implement in a fresh session for that plan (one work-burst); commit per task.
2. `bash scripts/gates/task-gate.sh <plan DoD commands>` → exit 0.
3. Visual work → capture + LOOK at screenshot (`/var/tmp/opencode/shots/`), add claim→evidence row.
4. Parallel review panel: ≥2 `@reviewer` + ≥2 `@requirements-reviewer` lanes in ONE batch; ≥1 APPROVE per
   family; zero unresolved blocking findings; fix → rerun affected lane + fresh confirmation.
5. Commit; update `state/session-state.json`, `state/handoff/latest.md`, `docs/activeContext.md`,
   `CHANGELOG.md`; END the session and `/new` with signposts.

## Cross-phase engineering rules

- Python 3.12 pinned via `uv` (`.python-version`), backend = `apps/api` (uv project).
- Schema changes only via Alembic migrations.
- Every stage writes `document_events`; every failure has a stable `error_code`.
- LLM/OCR/embeddings behind provider interfaces; deterministic tier must always produce a result.
- No secrets in repo; `.env.example` kept current.
- Strict types: Pydantic v2 / mypy (backend), `tsc --strict` (web).
- Performance numbers measured, never guessed; record commands + outputs in reports.

## Evidence ledger (claim → evidence)

| Claim | Evidence | Status |
|---|---|---|
| Planning docs complete | `docs/NORTH-STAR.md`, `docs/specs/001-ledgerlens.md`, 5 ADRs, roadmap, P1 plan | done |
| P1 walking skeleton | plan DoD (pending) | pending |
| … | … | … |
