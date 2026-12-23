# P6 screenshot gate review — /var/tmp/opencode/shots/p6/ (24 PNGs)

Independent `@observer` review of the Playwright captures from the live compose stack (real JWT
login) and the static demo snapshot journey.

## Verdict: PASS

- **`01-login.png`** — "Sign in" heading, Work email / Password fields and Sign in button visible;
  no demo banner in live mode. Info notice reads: “Sign in with the local admin account configured
  for this deployment (`LL_ADMIN_EMAIL` / `LL_ADMIN_PASSWORD`). Sessions use short-lived JWT access
  tokens stored in this browser.” No old "preview placeholder" / Plan-6 wording.
- **`13-settings-dark.png`** — System & models card visible. “Sign-in & session” shows
  `admin@ledgerlens.local`, “Signed in — JWT session”, Live API and the JWT/API-token note. “API
  tokens” card shows Token name field, Create token button and the row “E2E smoke token” with an
  Active badge, truncated `ll_…` prefix, scopes/dates and a Revoke button. No placeholder copy;
  dark text readable without clipping.
- **`05-detail-extraction.png`** — PDF source viewer renders the ACME invoice (not blank or a
  spinner) with the purple evidence overlay around Subtotal/Tax/Total Due labelled “Total (incl.
  tax)”; extraction fields and confidence badges visible. Confirms authenticated asset fetching
  (fetch → blob URL → PDF.js bytes) works under the nginx CSP.
- **Regression set** (`02-dashboard`, `03-upload`, `04-documents`, `09-review-queue`, `10-search`,
  `11-reconcile`, `12-jobs`, `14-dashboard-dark`, `15-mobile`, `16-not-found`) — navigation, tables,
  cards and modals intact; no blank panels, broken images or horizontal overflow; mobile documents
  stack cleanly; dark dashboard matches light layout.
- **Demo journey** (`demo-01` … `demo-07`) — DEMO banner, “Demo snapshot” sidebar and
  `demo@ledgerlens.local` intact; dashboard, PDF detail + overlay, review, search, reconcile, jobs
  and upload all render unchanged.

## P0

None.

## P1

None.

## P2 (non-blocking nits)

- `02-dashboard.png`, `14-dashboard-dark.png`, `demo-01-dashboard.png`: system status values are
  ellipsis-truncated (e.g. `qwen3-4b-ins…`, `google/embeddinggem…`).
- `09-review-queue.png`, `demo-03-review.png`: source-preview thumbnail for `incomplete_slip.pdf`
  is very small inside a mostly-white preview pane.
- `11-reconcile.png`, `demo-05-reconcile.png`: left report title truncated (“ACME SUPPLIES L…”).
- `01-login.png`: footer still reads “Preview build”, although the sign-in notice itself is updated.
