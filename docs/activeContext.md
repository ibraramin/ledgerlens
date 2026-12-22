# Active Context (rolling memory)

## Current task
**P5 frontend DONE** — final gate PASS 3/3 (log `/var/tmp/opencode/gates/gate-20261223-015420.log`:
api ruff/mypy/**242 tests**, web `tsc`/**22 files · 309 tests**/live+demo builds/**bundle 472,222 B gz**,
Playwright **10 live + 1 demo** passed, **24 screenshots**). Observer screenshot gate **PASS** after
round-1 fixes; parallel panel **R1/R2/R3/Q1/Q2 APPROVED** (R1's 2 blockers fixed in `b51d9cf`,
303→309 tests). **Next: P6 security/reliability/perf.**

## Project
- Repo: `/home/shafin/projects/ledgerlens` (main, no remote) · Brief: `docs/brief/Ai Engineer Task 1.3.pdf`
- Deadline: **2026-12-27** · North star: `docs/NORTH-STAR.md` · Spec: `docs/specs/001-ledgerlens.md`
- Master roadmap: `docs/plans/00-master-roadmap.md` · Completed plan: `docs/plans/05-frontend.md`
  · Next plan: `docs/plans/06-security-reliability-perf.md`

## Recent decisions (latest first)
- 2026-12-23 (P5, Option A): backend seams — `DELETE /api/v1/documents/{id}` (204/409/404, cascade +
  duplicate_of detach, blob unlink if unreferenced), `GET /documents` FR-5 filters via shared
  `DocumentFilters` + `sort`/`order` whitelist, `GET /api/v1/system/info` (secret-free, `auth.enabled=false`
  note), OpenAPI regenerated, 6 tests → backend 242. No migration.
- 2026-12-23 (P5): web stack — Vite 6 + React 18 + TS strict + Tailwind v4 tokens (dark/light) +
  React Router 7 (BrowserRouter live base `/`; HashRouter demo base `./`) + TanStack Query 5 +
  lucide-react + recharts 3 + lazy `pdfjs-dist` 6 + MiniSearch 7 (demo only) + Vitest/RTL/jsdom.
  Research-first copy record `docs/evidence/p5/RESEARCH.md` committed before UI copy.
- 2026-12-23 (P5): auth = local preview stub + P6 Bearer seam (`ledgerlens.auth.v1`, 12 h expiry,
  `Authorization` only when unexpired, `RequireAuth`, explicit "not a security boundary" notice);
  JWT/API-token endpoints and token settings UI remain P6 (labelled placeholder, no dead control).
  Bearer seam does not cover nav/img/PDF URLs — P6 must solve before enabling auth.
- 2026-12-23 (P5): PDF.js `.mjs` worker fetched once and wrapped in same-origin blob URL
  (`worker-src 'self' blob:`) because nginx serves `.mjs` as octet-stream+nosniff; bbox overlay
  uses normalized % coordinates from `extraction.evidence` (manual edits show "No source region").
  nginx CSP + `/ready` proxy; Vite demo meta-CSP plugin; no inline scripts; demo build copies
  `public/demo`.
- 2026-12-23 (P5): demo snapshot via `scripts/build_demo_snapshot.py` + `build_demo.sh` from clean
  compose over own fixtures → `apps/web/public/demo/` (10 docs: 9 completed / 1 failed, 4 needs-review,
  1 reconciliation, 10 jobs, 19+19 search presets, 3.5 MB; committed); `src/demo/**` in-browser
  `LedgerApi` (MiniSearch + presets, simulated upload/reprocess pipeline, 5-rule mini re-validator,
  reconcile diff + CROSS_DOC, CSV/JSON export only, localStorage persistence, reset invalidating all
  React Query caches + `ledgerlens:demo-reset` event).
- 2026-12-23 (P5): evidence `docs/evidence/p5/{RESEARCH,VERIFICATION,SCREENSHOT-REVIEW}.md`; bundle
  `/var/tmp/opencode/p5-bundle.txt`; screenshots `/var/tmp/opencode/shots/p5/` (24). Panel round 1
  R1 CHANGES_REQUESTED (demo reset cache invalidation; history invalidation after approve/reprocess)
  → fixed `b51d9cf` + 6 regression tests → R1 APPROVED + fresh R3 APPROVED; R2/Q1 APPROVED; Q2
  evidence corrections → APPROVED.
- Earlier (P1–P4): see `state/session-state.json` decisions (walking skeleton, ingestion/OCR, LLM
  tier/fusion/validation, schema/indexing/search/reconcile/exports/stats/jobs/SSE).

## In progress
- None — P5 closed; compose stack and llama-server are DOWN/stopped. Close commit at tip.

## Next (in order)
1. **P6 security/reliability/perf** (`docs/plans/06-security-reliability-perf.md`) in a fresh session:
   JWT login/refresh/logout + seeded admin, API tokens (create/list/revoke, SHA-256, shown once),
   auth on all endpoints except health/login/demo config, rate limits, upload hardening,
   prompt-injection tests, stale PROCESSING claim recovery, orphan upload blob GC, dedicated
   worker-llm queue, observability/metrics, load/perf tuning with measured numbers, P4/P5 residuals
   that fit P6 (Bearer asset URLs, search rank cursor, first rerank load, etc.).
2. P7 evaluation (Qwen accuracy, validation detection/FPR, reconciliation metrics, expanded search
   MRR, synthetic/degraded corpus) · P8 delivery (README, architecture/DB schema docs, EVAL/BENCHMARK
   reports, AI disclosure/prompts, walkthrough video, GitHub public repo + Pages demo).
3. Pending founder confirmations: north-star draft, repo name `ibraramin/ledgerlens`, walkthrough
   recording method, optional hosted backend (P8).

## Blockers / holds
- None blocking P6. Holds: no GitHub push until P8; never commit datasets/secrets/models; one plan
  per session.
- P5 residuals (non-blocking): auth stub until P6 (Bearer asset URLs pending); demo mini re-validator
  5 rules + XLSX live-only + reprocess always completes + upload dedupe name|size|lastModified; no
  unit tests for SSE parser/reconnect or PDF.js cancel lifecycle; text filters commit per keystroke
  (no debounce); virtual table scroll resets on refetch; live dist copies 3.5 MB demo assets; upload
  rejection-toast reset guard; DemoBanner test `staleTime: 0`; screenshot P2 framing nits.
- P2/P4 residuals unchanged (orphan upload blobs edge, stale PROCESSING claim recovery, worker-llm
  queue, unbounded deterministic numeric quantize, rank cursor under writes, canonical ts_rank vs
  BM25 scale, search total candidate cap, greedy line-item matching, auto-match target reuse, first
  rerank request ~12 s lazy model load, OpenAPI default example, SSE delivery beyond connected).
- Evidence: gate `gate-20261223-015420.log`; api checks 242; web 309; e2e logs; observer PASS;
  panel APPROVED.
