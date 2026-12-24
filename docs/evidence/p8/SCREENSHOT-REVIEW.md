# Plan 8 Screenshot / Visual Review — deployed demo, walkthrough frames, diagrams

- **Reviewer:** `@observer` (`ses_d599adc3effecz2qoHxMiXdAMj`), 2026-12-24, read-only visual review of
  files listed below.
- **Verdict:** **PASS** — no blocking visual defects. Non-blocking polish notes recorded below.
- **Gate rule:** screenshots/video frames are evidence of the running application, not just a green
  build; this record is the "actually looked" evidence for Plan 8.

## Assets reviewed

1. **Walkthrough frames (real local compose stack, 1440×900):** poster
   `docs/assets/walkthrough-poster.jpg` (t = 74.1 s, document-detail chapter), chapter frames
   `/var/tmp/opencode/p8-walkthrough/frames/{intro,upload,detail,correct,review,search,reconcile,jobs,wrapup,endcard}.jpg`,
   alternates `cand/{s138,d70,d74,j178,w197}.jpg`.
2. **Committed UI screenshots:** `docs/assets/screenshots/{dashboard,upload,document-detail,review-queue,search,reconcile,jobs,settings-dark,mobile,demo-dashboard}.png`.
3. **Diagrams:** `docs/assets/architecture.png`, `architecture-pipeline.png`, `schema.png`.
4. **Fresh local live + static-local E2E screenshots:** `/var/tmp/opencode/shots/p8/` (24 PNGs:
   `01-login` … `16-not-found`, `demo-01-dashboard` … `demo-07-upload`).

## Verdicts and observations

| Group | Verdict | Notes |
|---|---|---|
| A — Walkthrough frames + poster | **PASS** | Poster (`cand/d70` steady state) shows invoice detail, Total evidence bbox and extracted fields, caption legible. `correct` shows Version 2 Current + `extraction.updated` history; `review` shows blocking "No data extracted" + approval state; `reconcile`, `jobs`/`j178` (UNREADABLE_PDF dialog), `endcard` show expected content. Caption lower-third and green cursor marker are visible. `detail` frame at 62 s is mid-scroll; `search` at 136 s is a loading state; finished states occur in-video (`cand/d70`/`d74`, `cand/s138` with 4 hybrid results and score breakdown). Non-blocking. |
| B — Committed UI screenshots | **PASS** | `dashboard`, `document-detail`, `jobs`, `mobile`, `settings-dark` legible and finished; `demo-dashboard` shows the prominent DEMO banner. Non-blocking polish notes: `search.png` shows the expanded filter form with no result card in frame; `upload.png` is cropped to the processing queue (dropzone/heading above the fold); `settings-dark.png` shows an "E2E smoke token" row; system-status strings truncate with ellipses; `review-queue.png` source preview is small. README embeds `dashboard.png`; the rest are supporting artifacts. |
| C — Architecture / schema diagrams | **PASS** | `architecture.png` and `architecture-pipeline.png`: titles, legends (solid/dashed, colour keys), coherent top-down flow, no clipped or overlapping labels. `schema.png`: all table boxes and CASCADE / SET NULL edges legible when zoomed, no overlaps. Non-blocking: schema column detail is small at inline README width (click-to-zoom / SVG linked); architecture subtitle mentions the Graphviz render command. |
| D — Fresh local E2E screenshots | **PASS** | `02-dashboard`, `05-detail-extraction` (bbox overlay visible), `09-review-queue` (blocking finding), `11-reconcile`, `13-settings-dark`, `15-mobile` finished and legible; `demo-01-dashboard` / `demo-04-search` show DEMO banner, reset control, "Demo snapshot" sidebar and real search results. Same non-blocking notes as group B for `10-search` (filters only), truncated system strings, and the E2E smoke-token row. |

**Overall: PASS.**

## Actions taken / disposition

- The poster was re-cut from the first detail-chapter frame (58.3 s, loading skeleton) to the settled
  detail frame at 74.1 s (`scripts/walkthrough_video.py` now uses `detail.end − 6.5 s`); the
  committed poster and README/WALKTHROUGH references point at the new image.
- The walkthrough video was **not** re-recorded for the transient loading frames: every chapter's
  settled content is shown in-video (search results appear during mode switching; the end card
  closes the recording), and the observer marked the frames PASS.
- The committed screenshot polish notes (filter-only `search.png`, cropped `upload.png`, E2E token
  row in `settings-dark.png`, truncated system strings) are recorded here as non-blocking
  supporting-artifact notes; the README hero image is the finished dashboard. No product-code
  changes were made in P8 for them.
- Deployed-demo screenshots captured after the Pages deployment are reviewed in the appended
  addendum below.

## Live deployed-demo addendum

- **Reviewer:** `@observer` follow-up (`ses_d599adc3effecz2qoHxMiXdAMj`), 2026-12-24, screenshots
  captured by `e2e/demo.spec.ts` against https://ibraramin.github.io/ledgerlens/ (deployed via
  Pages run `51513736048`).
- **Assets:** `/var/tmp/opencode/shots/p8-deployed/demo-0{1-dashboard,2-detail,3-review,4-search,5-reconcile,6-jobs,7-upload}.png`.
- **Verdict: PASS** — all 7 pages fully rendered; no blank/error screens or failed assets; data
  populated (dashboard totals/charts, invoice with evidence bbox, "9 results" search, reconcile
  mismatch table, jobs table, completed upload queue); DEMO banner/reset visible on 01–04 and 06,
  sidebar "Demo snapshot" on all 7.
- **Non-blocking notes:** `demo-05`/`demo-07` have the top banner scrolled above frame;
  `demo-03` source preview is small; `demo-01` System-status strings truncate with ellipses. No
  browser URL bar in frame, so the github.io origin is established by the Playwright run log
  (`PW_DEPLOYED_URL`), not by pixels alone.
- Pre-deployment the same spec passed against a local `/ledgerlens/` subpath server
  (`/var/tmp/opencode/shots/p8-prefix/`, 1 passed 14.5 s).
