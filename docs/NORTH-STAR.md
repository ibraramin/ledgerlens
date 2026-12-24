# NORTH-STAR — LedgerLens

> **Owner:** founder (user). Agents read this file; they never rewrite it.
> Status: **confirmed 2026-12-24** (founder).

## Goal
Turn messy business documents — digital and scanned PDFs, images, Excel and CSV —
into **validated, searchable, auditable ledger data**, fully **locally and offline**,
fast enough for a ~1,000-page-per-batch workload, with a polished web product and
measured accuracy/evaluation evidence.

Why this project exists: it is a **5-day, deadline-driven portfolio build** for an
AI Engineer job application. It must read as a senior engineer's work: real scope,
real performance numbers, real tests, clean design, strong security, no hand-waving.

## Non-goals
- Not a multi-tenant SaaS billing product; single workspace/organisation is fine.
- No dependency on paid cloud APIs or API keys. Local-first by default; cloud LLM/OCR
  is an optional adapter only, never required to run or be graded.
- Not training or fine-tuning models. Off-the-shelf local models + deterministic code.
- No mobile app, no browser extension, no real-time collaboration.

## Current stage
**Plans 1–7 complete** (ingestion, extraction/validation, data/search/reconcile, frontend, security/reliability/performance, evaluation/benchmarks) → **Plan 8 delivery in progress** (public repo, Pages demo, walkthrough, submission checklist). Deadline: **2026-12-27** (5 days, full-time priority).

## Success metrics (measured, reported in repo)
| Area | Metric | Target |
|---|---|---|
| Submission | All 9 PDF deliverables present in repo + walkthrough video | 9/9 |
| Extraction | Field-level F1 on labelled invoice benchmark (incl. line items) | reported honestly; aim ≥ 0.85 on digital, ≥ 0.70 on scanned |
| Hallucination | Values emitted where GT is null (invented data) | **0** by design rule |
| Validation | Seeded-error detection rate / false-positive rate (synthetic suite) | ≥ 0.95 detection, low FP |
| Throughput | 1,000-page digital PDF ingest → validated | measured; goal ≤ 60 s end-to-end |
| OCR speed | Scanned pages / second on 16-core CPU | measured; goal ≥ 2 pages/s |
| API | Read-endpoint p95 under load; upload ack | measured; goals < 150 ms / < 250 ms |
| Reliability | Corrupt/edge-case corpus finishes with structured errors, no crashes | 100 % |
| Demo | Public GitHub Pages demo (static snapshot) + local Docker full stack | working |
| Quality | Backend + frontend tests green in CI; review panel passes | 0 blocking findings |

## Hard constraints
- Hardware: RTX 3050 Laptop **4 GB VRAM**, 16-core CPU, 14 GB RAM, Linux, no sudo assumption.
- No LLM/OCR API keys. Offline-capable: everything must run after a one-time model/dataset download.
- 5 calendar days; single developer; AI-assisted development **must be disclosed** in the repo.
- Deliverables & grading criteria per `docs/brief/Ai Engineer Task 1.3.pdf`
  (source code, README/setup, architecture + DB schema, working API + frontend,
  processing pipelines, automated tests, evaluation report with actual metrics,
  walkthrough recording, AI prompts + disclosure).

## Repo policy
- Project repo: `/home/shafin/projects/ledgerlens` (separate from the task/session folder).
- Commit per task; never commit secrets; never delete state history.
