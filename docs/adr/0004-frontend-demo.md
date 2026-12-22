# ADR-0004 — Frontend & public live demo

**Status:** accepted (2026-12-22) · **Owner:** orchestrator

## Context
Brief Task 6: React/Next.js UI for upload, progress, inspection, review, correction, search.
Founder also wants a **public live demo**; the only account available is GitHub (`gh` authenticated).
5-day budget.

## Decision
- **Vite + React 18/19 + TypeScript (strict) + Tailwind + shadcn-style local components +
  TanStack Query + React Router + lucide-react + recharts** (or lightweight SVG charts).
- **PDF/image viewer:** `pdfjs-dist` canvas render for PDFs, plain `<img>`/canvas for images with a
  normalized bbox overlay layer (absolutely positioned, % coordinates → works at any zoom); page
  image thumbnail endpoint `/documents/{id}/pages/{n}/image` for fast lists.
- **Live mode:** API base from `VITE_API_URL` (default same-origin `/api`, proxied by nginx in compose).
- **Demo mode (GH Pages):** Vite build with `VITE_DEMO=true` reads a precomputed snapshot under
  `public/demo/` (documents, extractions, findings, page images, PDFs, prebuilt MiniSearch index +
  chunk snippets/vector-lite scores) written by `scripts/build_demo_snapshot.*` from the real backend;
  client-side search (MiniSearch over snapshot; semantic simulated with precomputed query→results
  for the demo query set + fallback lexical), upload/corrections act on in-memory copy. Banner
  states: “Snapshot demo — run Docker for the live pipeline.” Deploy via GitHub Actions → Pages.
- **E2E:** Playwright runs against compose stack (live) and against `vite preview` demo build.

## Alternatives considered
- Next.js: better default story for some reviewers, but SSR needs a Node host (no GitHub-only hosting);
  static export loses API routes anyway. Vite SPA is lighter, faster to build/test, trivially static-exported.
- Hosted backend (Fly.io / Render / HF Spaces): credible “fully live” link but requires an account,
  card, or cold-start caveats. **Optional stretch** — ask founder at delivery; architecture supports it
  (single Docker image + env).
- Trpc/GraphQL: unnecessary; REST matches brief.

## Consequences / risks
- Two modes = discipline needed: demo data builder must be generated from real backend output to
  avoid drift; keep demo-mode code isolated in `src/demo/`.
- Bundle size: code-split PDF.js (dynamic import), route-level lazy loading.
