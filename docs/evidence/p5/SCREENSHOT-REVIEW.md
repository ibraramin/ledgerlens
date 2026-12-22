# P5 screenshot-gate review record

- **Artifacts:** 24 PNGs in `/var/tmp/opencode/shots/p5/` (1440×1000 viewport captures; `15-mobile.png` 390×844; `13-settings-dark.png` 1440×2075 and `14-dashboard-dark.png` 1440×1668 tall-viewport captures avoiding sticky full-page stitching).
- **Capture protocol:** Playwright journey asserts DOM state, dismisses toasts before capture (`dismissToasts`), parks pointer before scrolling (prevents hover changing the active field), waits for fonts/animations and for the evidence overlay box, verifies source thumbnail decode, and uses viewport screenshots (no full-page sticky-shell artifacts).
- **Reviewer:** independent `@observer` (vision) reviewed all 24 screenshots twice; `@vision` follow-up crops confirmed round-1 overlay/preview/layout findings before fixes.

## Round 1 — verdict: FAIL

P0/P1 defects reported against the first capture set:
- `05-detail-extraction` / `demo-02-detail`: promised evidence highlight/bbox not visible in the saved PNG (root cause: hover moved active field after scroll; DOM assertions passed, capture lost overlay) + toast covering a field.
- `13-settings-dark`: full-page capture split sticky shell mid-page (capture artifact).
- `11-reconcile`: toast covered diff data (Invoice date row).
- `09-review-queue`: expected source preview missing from the preview pane.
- `03`/`demo-06`/`demo-07`: toasts covering queue/job rows.
- `02`/`14`/`demo-01`: Healthy vs “Database: Unavailable” contradiction (`/ready` not proxied); Needs-review KPI number ≠ sublabel (failed docs counted as waiting for review); KPI labels underlined; clipped y-axis top tick; model-name orphan wraps; sparse chart area.
- `10`/`demo-04`: locale `mm/dd/yyyy` date pickers, `BM25/Vector/minsearch` jargon, faint demo rerank hint, tiny score text.
- `11`/`demo-05`: reconcile “Method” read “Identical / Within tolerance” on mismatch rows.
- `04`: right-edge row actions clipped; non-invoice rows shown as “—”.
- `08`/`08b`: only the dialog was captured, not the findings list; `demo-03-review` misnamed (detail dialog instead of review queue).
- `09` preview Approve looked enabled despite blocking findings (no adjacent hint; banner existed below fold).
- `16-not-found`: no recovery action.

## Fixes applied (commit `6a36be0` + `scripts/e2e.sh` updates)

- `/ready` proxied in nginx + Vite dev proxy; dashboard helper separates waiting-for-review from failed/unprocessed docs.
- Button disabled contrast; KPI card links `no-underline`; chart margins/height; status-aware reconcile comparison labels + “How compared” header; approve blocking hint linked with `aria-describedby`; search score names + “Ranking details” disclosure + `<1 ms` durations + readable rerank hint + text `YYYY-MM-DD` date filters with validation (no locale date pickers); documents filename identity fallback + action column padding/overflow fix; review preview fetches pages and shows a source thumbnail; model-name truncation; 404 recovery links; review queue `#review-blocked-hint`.
- E2E capture: pointer parked before scroll + overlay asserted/waited; toasts dismissed; viewport shots for sticky shell; split `08-detail-findings` (list) vs `08b-finding-dialog`; real `demo-03-review` (review queue + source preview); source thumbnail decode wait; readiness/count assertions.

## Round 2 — verdict: PASS

All prior P0/P1 issues verified fixed:
- Evidence overlay now painted in `05-detail-extraction.png` and `demo-02-detail.png` — pixel check on the 1440×1000 PNGs (exact accent `#4338ca` within viewer region x260–900, y280–1000): **1633 px** in each; box bounding regions `(649,575)–(788,631)` (live) and `(649,657)–(788,713)` (demo), ≈140×57 px including the “Total (incl. tax)” label chip, over the Total Due block on the rendered invoice.
- `13-settings-dark`: normal topbar/sidebar at top, System & models card intact (no mid-page split).
- No toast overlays data in `03`/`05`/`11`/`demo-06`/`demo-07`.
- `09-review-queue` and `demo-03-review`: preview pane populated with `Page 1 · source preview` thumbnail + fields/findings; `demo-03` is the real review queue (list + preview, 4 rows).
- `02`/`14`/`demo-01`: `Healthy` + `Database: Ready` consistent; Needs review counts match sublabels (`2` waiting + `1` failed live; `4` + `1` demo); no KPI underlines; y-axis ticks fully visible; model values on one line.
- `10`/`demo-04`: text `YYYY-MM-DD` date filters, Score labels (`Keyword/Meaning/Combined/Rerank score`), `Ranking details` disclosure, readable rerank hint.
- `11`/`demo-05`: mismatch rows use outcome wording (`Values differ`, `Outside tolerance`, `Not similar`, `Different after normalization`).
- `04`: actions inside card with margin; `truncated.pdf`/`incomplete_slip.pdf` shown as primary identity.
- `08` findings list and `08b` dialog both present; `16-not-found` has “Back to dashboard” + “Search documents”.
- Skim of remaining frames (01, 06, 07, 12, 15): OK.

Remaining **P2 nits** (non-blocking, recorded in VERIFICATION residuals): some viewport crops place title/filters/results below frame (`03`, `10`, `11`, `demo-03`, `demo-04`, `demo-05`); demo banner scrolled out of frame in `demo-02`/`demo-05`/`demo-07`; source thumbnail text tiny at 110 DPI; `08` approve hint wraps Delete to a second line; reconcile left-card titles truncate; `demo-06` queued dates wrap; dashboard volume card sparse on single-day data.

**Verdict: PASS** (all prior P0/P1 fixed and verified; remaining items P2 only).
