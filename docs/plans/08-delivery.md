# Plan 8 — Delivery: docs, public repo, Pages demo, walkthrough, final gates

- **Owner:** orchestrator · **Status:** draft (refine at session start) · **Est:** 5–6 h
- **North-star link:** brief Deliverables 1–9; “AMAZING” presentation for hiring reviewer.
- **Spec refs:** §17 traceability matrix, ADR-0004, NORTH-STAR metrics.

## Scope
- Docs: `README.md` (hero pitch, feature list, architecture diagram, quickstart Docker + local dev,
  demo link, screenshots/GIF, measured metrics summary, repo map, license, disclosure link);
  `docs/ARCHITECTURE.md` (+ exported SVG/PNG diagram, request/pipeline sequence, scaling notes);
  `docs/SCHEMA.md` (ER diagram + data dictionary + index rationale); `docs/PIPELINES.md` (formats,
  OCR preprocessing, tiered extraction, validation rules table, reconciliation); `docs/TESTING.md`;
  `docs/AI_DISCLOSURE.md` (how AI assistance was used, tools, human verification, prompt ownership);
  `docs/PROMPTS.md` (all production prompts + versions + design rationale); `docs/WALKTHROUGH.md`
  (script, timestamps, links); `docs/openapi.json`; LICENSE (MIT for code; dataset licenses noted).
- Public demo: build demo snapshot (`VITE_DEMO=true`), GitHub Actions Pages workflow, verify live
  URL returns 200 and pages load (screenshots via Playwright on the deployed URL); README demo
  link + snapshot banner; demo snapshot includes representative docs (review queue, findings,
  low-confidence, search, reconcile example, Excel/CSV doc, failed job).
- Public repo: `gh repo create ibraramin/ledgerlens --public` + push (ask founder at session start);
  repo settings description/topics; CI badge; releases/tag `v1.0.0`; ensure no secrets/large dataset
  blobs in history (`git ls-files` audit, `.gitignore` verified, dataset licenses).
- Walkthrough video: script covering problem → live upload (batch) → queue → detail + evidence
  overlay → correction + revalidation → review queue → search (hybrid) → reconcile → jobs/retry →
  eval numbers → architecture; record (founder records or scripted Playwright/ffmpeg capture to be
  decided with founder); upload unlisted/Drive/YouTube; link in README + WALKTHROUGH.md.
- Submission checklist vs brief deliverables 1–9 + Tasks 1–7 mapped to evidence; final full CI green;
  final parallel review panel (≥2 reviewer + ≥2 requirements lanes on whole deliverable); handoff
  with signposts; tag commit.

## DoD
`task-gate.sh`: full backend+frontend test suites; `curl -fsS <pages-url>` 200; `docs/DELIVERABLES.md`
checklist all checked with links/paths; CI latest run green (gh run list); `git status` clean;
tag pushed. Exit 0. Screenshot of deployed demo observed.

## Acceptance
- A stranger can: open repo → understand in 2 min → click live demo → run `docker compose up` and
  reproduce the flow → read actual metrics → watch walkthrough. All 9 deliverables exist and are linked.
- No secrets, no unlicensed data, no TODO placeholders in deliverables.
