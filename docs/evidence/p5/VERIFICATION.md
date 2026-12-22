# P5 verification evidence — Frontend product (UI/UX, viewer + overlay, demo snapshot)

- **Date:** 2026-12-23 · **Hardware:** 16 vCPU, 14 GB RAM, RTX 3050 Laptop (4 GB), Linux
- **Plan:** `docs/plans/05-frontend.md` (Refinements: founder approved Option A) · **Spec:** FR-6, ADR-0004, §10 web security
- **Research-first gate:** `docs/evidence/p5/RESEARCH.md` (recorded before any UI copy; viewers, terminology, density/tables, microcopy, WCAG 2.2 AA, anti-patterns, sources)
- **Commits:** `e716796` backend seams → `d8c05ee` deps/plan → `355160b` research → `6b4e43c` foundation/design system/login → `134ed46` pages/demo/E2E → `6a36be0` screenshot-gate polish → `b51d9cf` panel R1 fixes (+ close commit at tip)

## DoD gate (3 commands, all exit 0)

Command:
`bash scripts/gates/task-gate.sh "bash scripts/api_checks.sh" "bash scripts/web_checks.sh" "bash scripts/e2e.sh"`

Final log: `/var/tmp/opencode/gates/gate-20261223-015420.log` — log ends `--- PASS [3/3]`; the task-gate console printed `GATE PASSED (3 command(s))` (that line is echoed to stdout, not teed into the log).

| Step | Command | Observed (final run) |
|---|---|---|
| 1 | `bash scripts/api_checks.sh` | ruff `All checks passed!`; mypy `Success: no issues found in 53 source files`; pytest **242 passed** in 43.86 s (236 before P5 + 6 seam tests) |
| 2 | `bash scripts/web_checks.sh` | `tsc --noEmit` clean; vitest **22 files / 309 tests passed**; `vite build` (live) OK; `vite build` (`VITE_DEMO=true`) OK; bundle report `/var/tmp/opencode/p5-bundle.txt` — live gzip total **472,222 bytes** (main `index-*.js` 85 KB gz + CSS 11.6 KB gz; `pdf-*.js` 149.7 KB gz in its own lazy chunk; `pdf.worker.min.mjs` 1.27 MB loaded lazily via blob worker); demo `dist-demo` 6.3 MB incl. 3.5 MB snapshot assets |
| 3 | `bash scripts/e2e.sh` | live Playwright **10 passed** (23.4 s) on clean compose stack; demo-mode Playwright **1 passed** (16.2 s) on `vite preview` static build; **24 screenshots** in `/var/tmp/opencode/shots/p5/`; gate-step logs: `/var/tmp/opencode/p5-e2e-live.log` + `/var/tmp/opencode/p5-e2e-demo.log` (match final gate log); console copy of gate stdout `/var/tmp/opencode/p5-final-gate-console.log`; `/var/tmp/opencode/p5-e2e-run.log` is the preceding standalone run (01:41, 22.8 s / 15.5 s); stack down after run |

## Claim → evidence

| Claim | Evidence (code / test / artifact) | Observed |
|---|---|---|
| Research-first copy gate | `docs/evidence/p5/RESEARCH.md` (viewer types, terminology, formats, microcopy, WCAG, sources), written before UI copy; components use its vocabulary (`Supplier`, `Invoice number`, `Needs review`, `Possible duplicate`, `Source: page N`, `92% · High confidence`, verb+object buttons) | recorded; UI inspected in screenshots |
| Backend seams (Option A) | `api/routes/documents.py` (`DELETE /documents/{id}` 204/404/409 cascade+blob; extended `GET /documents` with FR-5 `DocumentFilters` + whitelisted `sort`/`order`), `api/routes/health.py` (`GET /system/info` no secrets), `schemas.py`, `docs/openapi.json` regenerated, `tests/test_plan5_seams.py` (6 tests) | `242 passed`, OpenAPI freshness test green |
| Design system & shell | `src/styles.css` Tailwind v4 tokens (light/dark, AA-checked), `src/theme.ts`, `components/ui/*` (Button, Card, Badge, Field/Input/Select/Textarea/Checkbox, Dialog/ConfirmDialog, Toast, Skeleton, Tabs, ConfidenceChip, StatusBadge, SeverityBadge, FormErrorSummary, Empty/ErrorState, PageHeader), `components/layout/AppShell` sidebar/topbar/mobile drawer/demo banner, `LoginPage` | designer browser checks + E2E auth/theme/mobile; screenshots 01, 02, 13, 14, 15 |
| Typed data layer + P6 seam | `src/types.ts` (all P4/P5 DTOs), `src/api/client.ts` (ErrorEnvelope parsing, Bearer token seam), `src/api/endpoints.ts` (every endpoint), `src/api/sse.ts` (fetch SSE parser, reconnect, fallback flag), `src/auth/*` (local stub login, 12 h expiry, `RequireAuth`), `src/data/DataContext.tsx` (`LedgerApi`, live + demo adapters) | unit tests (`format`, `domain`, `api-error`, `tokenStore`, `liveApi`); login/logout E2E |
| Pages: Dashboard + Upload | `pages/DashboardPage.tsx` (KPI cards linking to filtered views, 14-day volume & severity charts with data-table alternatives, top suppliers, recent docs, system status, first-run onboarding), `pages/UploadPage.tsx` (dropzone, client validation, batch name, upload, duplicates, tracked queue with SSE + polling fallback, stage stepper, reprocess) | live E2E steps 02/03/09; demo E2E; screenshots 02, 03, 14, demo-01, demo-07 |
| Pages: Documents + Review queue | `pages/DocumentsPage.tsx` (URL-synced FR-5 filters, chips, sort/order, windowed rows >30, bulk reprocess/delete, export CSV/XLSX/JSON, pagination, mobile cards), `pages/ReviewQueuePage.tsx` (composite listbox j/k/Enter/a/? shortcuts, preview with source thumbnail, confidence chips, open findings, approve, 409 blocking guidance) | `DocumentsPage.test.tsx` 13 tests, `ReviewQueuePage.test.tsx` 10 tests, helper/virtual tests; live E2E steps 04/05; screenshots 04, 09, 15, demo-03 |
| Page: Document detail (viewer + evidence) | `pages/DocumentDetailPage.tsx` + `document-detail/*`: lazy PDF.js canvas (blob worker for MIME/nosniff), image pages, spreadsheet notice; normalized % bbox overlay from `evidence[field]`; `Source: page N`/hover/focus linking; editable scalar fields (13 manual fields) + line-items editor with confidence chips + math hint + reason + `FormErrorSummary`; findings resolve/ignore with required note; history timeline; raw text; approve (409 → findings tab), reprocess, delete, client JSON export, original file, reconcile link; multi-record selector; URL state (`record`, `page`, `field`, `tab`) | 34 helper tests + 13 integration tests; live E2E step 02/04 (manual approve success covered by component tests; live E2E covers 409-block → ignore → auto-approve); screenshots 05, 06, 07, 08, 08b; demo-02; overlay pixel check: exact accent `#4338ca` in viewer region x260–900,y280–1000 = **1633 px** in both 05 (bbox `(649,575)-(788,631)`) and demo-02 (bbox `(649,657)-(788,713)`) |
| Pages: Search, Reconcile, Jobs, Settings | `SearchPage` (keyword/semantic/hybrid, filters incl. rule/has_findings/date text inputs, snippets highlighted, score pills, Ranking details disclosure, cursor “Load more”, degraded/reranked notices), `ReconcilePage` (auto-match, manual pair incl. record indexes, report list, diff field table with status-aware “How compared”, line-item pairs/unmatched, source link), `JobsPage` (filters, table, detail dialog, retry, reprocess document, reprocess all failed), `SettingsPage` (system info, health/ready, P6 tokens placeholder + session, appearance) | helper tests: search 19, reconcile 18, jobs 11, settings 5 (= 53); E2E steps 06/07/08/09; screenshots 10, 11, 12, 13, demo-04, demo-05, demo-06 |
| Demo snapshot mode | `src/demo/{snapshot,validate,search,api,index}.ts` (in-browser `LedgerApi`: MiniSearch keyword + precomputed semantic/hybrid presets, FR-5 filters, simulated upload/reprocess pipeline, client re-validator for 5 rules, reconcile diff + CROSS_DOC find, approve/resolve/delete, CSV/JSON export, localStorage persistence, reset; assets via `APP_BASE`), `scripts/build_demo_snapshot.py` + `build_demo.sh`, `apps/web/public/demo/` | 32 demo tests; `build_demo.sh` → `DEMO-SNAPSHOT OK` (`/var/tmp/opencode/p5-demo-build.log`): 10 docs (9 completed, 1 failed `truncated.pdf`/`UNREADABLE_PDF`), 4 needs review, 1 reconciliation, 10 jobs, 11 chunks, 19 semantic+19 hybrid presets, 6 page images + 10 originals = 3.5 MB; demo E2E passed; screenshots demo-01…demo-07 |
| Security headers / static CSP | nginx `Content-Security-Policy` (server + `/assets/`, incl. `frame-ancestors 'none'`) + `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`; `/ready` proxied; Vite build plugin injects a meta CSP for `VITE_DEMO=true` mirroring the nginx CSP for directives supported in a meta tag (`frame-ancestors` is ignored in meta and enforced by the nginx header; demo build is hash-routed static hosting); PDF.js worker as same-origin blob (`worker-src 'self' blob:`); base `./` only for demo, `/` for live; no inline scripts | live + demo E2E diagnostics: zero page errors / zero CSP violations; CSP present in `dist-demo/index.html` |
| Accessibility | labels/aria-describedby/aria-invalid on filters & edit form, FormErrorSummary focus, aria-live for queue/scan/progress/toasts, role=progressbar, composite listbox + focus-scoped shortcuts dialog, dialogs focus trap, 24 px targets, text+icon (never colour alone), skip link | component tests + E2E keyboard/auth flows; observer a11y notes |
| Screenshot gate | 24 screenshots `/var/tmp/opencode/shots/p5/`; full record in `docs/evidence/p5/SCREENSHOT-REVIEW.md`; independent `@observer` reviewed all 24 shots twice: round 1 FAIL (bbox highlight not painted, sticky split artifact, toasts covering data, 09 preview, status copy, etc.) → fixes (`6a36be0`) + re-shoot → round 2 **PASS** (all prior P0/P1 fixed; remaining P2 nits only) | observer second-pass verdict `PASS`; pixel checks confirm overlay boxes in 05 & demo-02 (1633 exact-accent px in viewer region each) |
| Bundle/perf | lazy routes (React.lazy), lazy PDF.js chunk, MiniSearch only used by demo store (dashboard chunk 460 KB raw in demo build), recharts in Dashboard chunk; live main JS 85 KB gz / CSS 11.6 KB gz; total 472 KB gz incl. lazy chunks | `/var/tmp/opencode/p5-bundle.txt` |
| Backend regression | `scripts/api_checks.sh`: ruff, mypy (53 files), pytest 242; OpenAPI regenerated | gate step 1 |
| Test totals | 22 Vitest files / **309** tests (component: DocumentsPage 13, ReviewQueuePage 10, DocumentDetailPage 13, DemoBanner 1, UploadPage 2, DateFilterInput, etc.; helpers: dashboard 22, upload 21, detail 34, search 19, reconcile 18, jobs 11, settings 5, documents + virtual, demo store 32, core lib/auth/data; sum of `it()`/`test()` across 22 files = 309); 10 live + 1 demo Playwright flows | gate steps 2–3; counts re-checked by Q2 audit |
| Review-panel fixes (R1 blockers) | `DemoBanner.tsx` invalidates all React Query caches after `resetDemo()` + dispatches `ledgerlens:demo-reset` (UploadPage clears local queue/ready/duplicates, ignores in-flight upload); `DocumentDetailPage.tsx` invalidates `document-history` on approve, reprocess, and terminal transitions; demo CSV neutralization aligns with backend whitespace probe; `e2e/demo.spec.ts` reset verified in place without reload | `DemoBanner.test.tsx` (reset refetches active query, stales inactive cache, dispatches event, toast), `UploadPage.test.tsx` (reset event clears state; in-flight upload ignored), `DocumentDetailPage.test.tsx` (history refetch after approve and after reprocess), `demoApi.test.ts` (leading-whitespace/tab/CR formula); final gate `gate-20261223-015420.log` (309 tests, E2E live 10 + demo 1) |
| Holds honored | `git remote -v` empty (no push before P8); no datasets/secrets/models committed (`git ls-files` check); demo snapshot derived only from repo's own test fixtures; one plan (P5) | verified at close |

## Review panel

**Round 1 (pre-fix):** R1 reviewer `CHANGES_REQUESTED` (2 blocking: (1) `DemoBanner` reset did not
invalidate TanStack Query caches, so mounted pages kept stale demo data; (2) approve/reprocess did
not invalidate `["document-history", id]`, so a mounted History tab missed events) · R2 reviewer
`APPROVED` (0 blocking) · Q1 requirements-reviewer `APPROVED` (~30/30 FR-6/Plan-5 capabilities
present/reachable, no scope creep, no dead ends, holds honored) · Q2 requirements-reviewer
`CHANGES_REQUESTED` (evidence-text corrections only: gate-log final line wording, pixel-check
count/region precision, e2e-run log provenance, stale test sub-counts).

**Fixes (commit `b51d9cf`):** `DemoBanner.tsx` awaits `qc.invalidateQueries()` after `resetDemo()`
and dispatches `ledgerlens:demo-reset`; `UploadPage.tsx` clears local selection/tracked/duplicates
on that event with cleanup and a reset-generation guard for in-flight uploads; `DocumentDetailPage`
invalidates `document-history` on approve, reprocess and terminal transitions; `demo/api.ts` CSV
formula neutralization probes the first non-whitespace char like the backend; `e2e/demo.spec.ts`
verifies reset in place without a manual reload. New regression tests: `DemoBanner.test.tsx` (1),
`UploadPage.test.tsx` (2), `DocumentDetailPage.test.tsx` history-after-approve/reprocess (+2 → 13),
`demoApi.test.ts` whitespace formula (+1 → 32) → **309 tests / 22 files**. Evidence corrections
applied (`VERIFICATION.md`, `SCREENSHOT-REVIEW.md`). Re-ran full gate → `gate-20261223-015420.log`
PASS 3/3 (242 backend; 309 web; live 10 + demo 1 Playwright; 24 screenshots).

**Round 2 (post-fix):** R1 re-review `APPROVED` (both blockers resolved, code+tests verified) ·
Q2 re-review `CHANGES_REQUESTED` only for 3 one-line doc count/dimension mismatches → corrected →
Q2 confirm `APPROVED` (all discrepancies resolved) · fresh confirmation reviewer R3 `APPROVED`
(post-fix delta correct, no regressions, evidence matches `gate-20261223-015420.log`) · R2 and Q1
stand `APPROVED`. **Requirement met: ≥1 APPROVE per family (reviewer: R1/R2/R3; requirements: Q1/Q2),
zero unresolved blocking findings.**

**Non-blocking notes recorded (no action this phase):**
- R1: no unit tests for SSE parser/reconnect or PDF.js cancel/destroy lifecycle (E2E happy path
  only); text filters commit per keystroke (no debounce); virtual table scroll position resets on
  data refetch.
- R2: Bearer seam does not cover navigation/img/PDF URLs (fine while auth disabled; P6 must solve
  before enabling JWT); live dist copies the 3.5 MB `demo/` assets (harmless redundancy);
  `e2e.sh` screenshot count includes any PNG in the dir.
- R3: UploadPage upload-rejection toast (and reprocess toast) lack the reset-generation guard
  (demo-only cosmetic race); `DemoBanner.test.tsx` uses default `staleTime: 0` (production
  invalidation path verified correct).

## Residuals / notes (non-blocking)

- Auth is a local preview stub + Bearer seam (JWT/refresh/API tokens belong to P6; Settings token panel is an explicit P6 placeholder).
- Demo mode limitations: mini re-validator covers 5 rules (others preserved from snapshot); reprocess always completes; upload dedupe by name|size|lastModified; XLSX export rejected with pointer to live mode; rerank disabled with note; semantic search falls back to lexical with `degraded` when query not in presets.
- PDF.js worker is fetched as text and wrapped in a blob URL because nginx serves `.mjs` as `application/octet-stream` with `nosniff`.
- First rerank request loads `bge-reranker-base` (~12 s once) — shared P4 residual.
- P2/P4 residuals unchanged (orphan upload blobs edge, stale PROCESSING claim recovery, worker-llm queue, rank cursor under writes, etc.).
- Screenshot P2 nits: some viewport shots crop titles/results below fold; dashboard volume card sparse on single-day data; reconcile left-card titles truncate; demo-02/05/07 banner scrolled out of frame.
- Review-panel non-blocking notes (R1/R2/R3 above): SSE/PDF-lifecycle unit tests, filter debounce,
  virtual scroll preservation, Bearer seam for asset URLs before P6 auth, demo-asset exclusion from
  live dist, upload rejection-toast reset guard, DemoBanner test staleTime.
