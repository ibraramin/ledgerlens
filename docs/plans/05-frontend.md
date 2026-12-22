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
