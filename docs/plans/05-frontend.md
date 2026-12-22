# Plan 5 — Frontend product (UI/UX, viewer + evidence overlay, demo snapshot)

- **Owner:** orchestrator · **Status:** draft (refine at session start) · **Est:** 8–10 h
- **North-star link:** brief Task 6 + the “AMAZING, deliver a punch” bar — polished, fast, usable UI
  and a public demo that makes the project tangible for a hiring manager.
- **Spec refs:** FR-6, ADR-0004, §10 web security, screenshot gate.

## Scope
- Design system pass (delegate visual work to `@designer`): Tailwind theme, dark/light, typography,
  spacing, motion (subtle), toast/empty/skeleton/error states, keyboard shortcuts, a11y (labels,
  focus rings, aria-live), responsive ≥ 768 px + mobile usable. Audit “textual” copy separately
  (research-first gate: wording for reviewer/analyst roles).
- Pages/components: Login; Dashboard (KPI cards, charts, recent docs, system status); Upload
  (dropzone, queue, SSE progress with stage labels, duplicate/failed markers); Documents (filters,
  virtualized table, sort, bulk reprocess/export/delete, pagination); Document detail (viewer tabs
  PDF/image/table + overlay layer highlighting active field bbox on hover/click; editable form with
  confidence chips + evidence jump; line-items editor; findings panel resolve/ignore; history
  timeline; reprocess; reconcile; export; raw text); Review queue (keyboard j/k, approve, filters);
  Search (mode toggle, filter panel, snippets, score breakdown, took_ms); Reconcile (pair picker,
  auto-run, diff view); Jobs/Failures (bulk retry); Settings (API tokens, system info, thresholds).
- API client: typed fetch wrapper + TanStack Query; SSE hook with polling fallback; auth token
  handling (P6 endpoints; stub login in P5 if P6 not landed — coordinate).
- Demo snapshot pipeline: `scripts/build_demo_snapshot.*` exports from real backend → `apps/web/public/demo/`
  (docs, extractions, findings, page images, PDFs, search index preset); `src/demo/` mode switch via
  `VITE_DEMO`, banner, in-memory corrections, MiniSearch lexical search + precomputed semantic answers.
- Tests: Vitest unit (formatters, confidence/status helpers, demo store); Playwright E2E (upload →
  progress → detail → edit → approve; review queue; search modes; reconcile; jobs; auth) + screenshots
  for every page/screenshot gate into `/var/tmp/opencode/shots/p5/…`; demo-mode E2E against `vite preview`.
- Perf: route-level code splitting, lazy PDF.js, virtualized tables, image thumbnails.

## DoD
`task-gate.sh`: web `npm run typecheck && npm run test -- --run && npm run build`;
Playwright `npx playwright test` (live compose + demo build) exit 0; screenshots list exists and
was observed by orchestrator (`@observer` on key screens); bundle size report recorded. Exit 0.

## Acceptance
- Every FR-6 capability reachable in UI; no dead ends; errors shown gracefully; loading states real.
- Evidence bbox highlighting matches highlighted field in PDF/image/table; edits persist + revalidate.
- Demo build works fully static (no API): browse, inspect, edit locally, search.
- Screenshot gate: all key screens reviewed for layout/overflow/contrast; findings fixed.

## Refinements (session start, 2026-12-22 — founder approved Option A)
- **Backend seams included in P5 (Option A, no schema migration):**
  `DELETE /api/v1/documents/{id}` → 204 (409 `WRONG_STATE` while queued/processing; cascade rows;
  blob deleted; 404 unknown; tests), `GET /api/v1/documents` extended with the FR-5 filter set via
  `DocumentFilters` (`doc_type`, `supplier`, `currency`, `invoice_date_from/to`, `total_min/max`,
  `created_from/to`, `batch_id`, `validation_rule`, `has_findings`, `status`, `needs_review`) plus
  `sort`/`order`, and `GET /api/v1/system/info` (version, extraction mode, providers/models,
  search/validation limits — no secrets).
- **Auth boundary:** P5 ships a local-only stub login + P6-compatible Bearer-token seam (`Authorization`
  header when stored token present, expiry, logout). Real JWT/refresh/API-token endpoints stay P6;
  the Settings token panel is a labelled P6 placeholder (not a dead end).
- **Research-first gate:** `docs/evidence/p5/RESEARCH.md` (viewer types, questions, terminology,
  density, confidence/evidence affordances, microcopy) is written before any UI copy.
- **Web stack:** Vite 6 + React 18 + TS strict + Tailwind v4 (`@tailwindcss/vite`) + React Router 7 +
  TanStack Query 5 + lucide-react + recharts 3 + `pdfjs-dist` 6 (lazy) + MiniSearch 7 (demo) +
  Vitest/Testing Library.
- **Demo snapshot:** `scripts/build_demo_snapshot.py` exports real backend data (docs, extractions,
  findings, pages/images/PDF, stats, search preset) → `apps/web/public/demo/`; `src/demo/` store
  (in-memory edits/resolve/approve/reconcile + demo upload) + MiniSearch search with precomputed
  semantic presets; enabled by `VITE_DEMO=true`.
- **Security headers:** nginx CSP (`default-src 'self'; script-src 'self'; style-src 'self'
  'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; worker-src 'self' blob:;
  frame-ancestors 'none'; base-uri 'self'; form-action 'self'`) mirrored by a meta CSP in
  `index.html`; verified live with zero CSP/console errors in Playwright.
- **DoD commands (runnable):**
  1. `bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh"`
     where `web_checks.sh` = `cd apps/web && npm run typecheck && npm run test -- --run && npm run
     build && npm run build:demo` + bundle-size report `/var/tmp/opencode/p5-bundle.txt`.
  2. `bash scripts/e2e.sh` — compose up (db/api/worker/web), run Playwright live projects, then
     build demo + `vite preview` Playwright demo project, capture screenshots in
     `/var/tmp/opencode/shots/p5/`, tear down; exit 0.
  3. Screenshot observation via `@observer`/`@vision` recorded in evidence.
