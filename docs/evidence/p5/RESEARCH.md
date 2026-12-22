# LedgerLens Plan 5 — Research-First UI Evidence

**Prepared:** 22 Dec 2026 · **Scope:** Plan 5 web UI — offline, local-first invoice/document intelligence for a 5-day AI Engineer portfolio build.
**Method & legend:** synthesis of official design-system, government content-design, W3C/WAI and AI-UX guidance, live-checked 22 Dec 2026. `[Key]` citations resolve to URLs under Sources; `(inference)` marks a design judgment not stated verbatim by the cited source.

## What this means for Plan 5 (synthesis — inference)

- Make the default experience an AP review cockpit; wrap an evaluator "try it" path around it and keep operator depth one click away — density and vocabulary switch by task, not by theme.
- Use three densities only: 3–5 one-line KPI cards, queue tables with a comfortable/compact toggle, and a split source-document + editable-fields workspace.
- Standardise one vocabulary across table, detail and export: **Supplier** (or **Vendor** for a US-first audience), explicit tax basis, `92% · High confidence`, `Source: page 2`, `Possible duplicate`.
- Label every action verb + object; confirm only irreversible actions and use Undo for routine review actions; treat the accessibility checklist in §5 as acceptance criteria.

## 1. Viewers & questions

One product, three reading modes: adapt density and vocabulary to the job rather than inventing a separate design language for each viewer. `(inference)`

### Hiring manager / technical reviewer — "Is this a credible AI engineering project?"

1. **"What does it do, and for whom?"** → Above the fold: one sentence ("Turns invoice PDFs into checked, searchable records — locally"), 3–5 outcome KPIs and a `Try the demo` CTA; defer depth to links. `[NN/g Disclosure]` `[NN/g Dashboards]` `(count inference)`
2. **"Can I see it work without reading setup docs?"** → Show the demo banner, a seeded sample invoice and a three-step path (`Upload → Review → Reconcile/Search`), each step linking to a live screen. `[GOV.UK Banner]` `[Polaris Banner]` `(inference)`
3. **"Is the engineering credible and inspectable?"** → A System status card (models, local-only data path, thresholds summary, test/eval link) plus architecture detail behind a tab or repo link. `[HAX G11]` `[NN/g Disclosure]` `(inference)`
- **Density & language:** 4–6 one-line cards and short paragraphs; plain technical English, expand every acronym on first use; keep architecture jargon in the repo. `(inference)`

### AP / finance analyst — "What needs my attention, and can I trust it?"

1. **"What needs me now, and why?"** → Review queue ordered by risk, one row per invoice with Supplier, Invoice number, Status, Amount, Due date and a plain reason (`Tax mismatch`); dashboard KPIs click through to the filtered queue. `[NN/g Tables]` `[Polaris Badge]`
2. **"Is the value right, and where do I check it?"** → Split view: source page with bbox highlight beside editable fields with confidence and `Source: page 2`; show the PO/receipt delta next to the value; raw text behind a tab. `[NN/g Tables]` `[HAX G11]` `[Polaris Number]`
3. **"What happens when I correct, approve or ignore?"** → One explicit primary action (`Approve invoice`, `Save correction`), inline validation, a visible saved state, audit history and a next-item path. `[GOV.UK Buttons]` `[NN/g Errors]`
- **Density & language:** high-density split view and compact table; AP domain words are fine (PO, GRN, three-way match, VAT/GST); keep ML terms (`embedding`, `logit`, `threshold_pct`) off review screens. `(inference)`

### Engineer / operator — "Is the pipeline healthy, and can I fix it?"

1. **"Is the pipeline healthy right now?"** → Jobs/Failures table with state, stage, duration, retry count, last-run time and queue depth; top-line `Healthy`/`Degraded` status with "as of" time. `[NN/g Tables]`
2. **"What failed, and how do I retry safely?"** → Failure row opens a detail panel with a plain summary, expandable technical detail, affected-document link and two actions (`Retry job`, `Reprocess document`). `[NN/g Tables]` `[NN/g Errors]`
3. **"How are models, thresholds, rules and data configured?"** → Settings as sectioned forms showing current value, effect and last changed; state local-only storage and file location; put reset/delete in a danger zone. `[HAX G11]` `[NN/g Disclosure]` `(inference)`
- **Density & language:** dense table + side panel; monospace IDs/timestamps (local + UTC); technical terms allowed in logs/settings, but keep failure summaries readable for non-engineers. `(inference)`

## 2. Terminology & formats

### 2.1 Field labels

| Concept | Recommended UI label / copy | Avoid | Evidence |
|---|---|---|---|
| Supplier | **Supplier** consistently (switch to **Vendor** only for a US-first audience) | Mixing Supplier / Vendor / Payee | Xero files bill contacts as Suppliers; QuickBooks' AP glossary says "supplier or vendor". `[Xero Contacts]` `[QuickBooks AP]` |
| Invoice ID | **Invoice number** | "Ref" or "Inv #" as the only label; internal UUID as title | UK invoice rules require a unique identification number; lead with a human-readable record identifier. `[GOV.UK Invoices]` `[NN/g Tables]` |
| Dates | **Invoice date**, **Due date**, **Supply date** (only if different) | Bare "Date"; using due date as invoice date | HMRC distinguishes time of supply from date of issue. `[HMRC VAT Invoice]` |
| Line items | **Description**, **Qty**, **Unit price**, **Tax rate**, **Line total** | "Rate" for unit price; "Amount" alone in a line table | HMRC requires quantity, VAT rate and unit price per line. `[HMRC VAT Invoice]` |
| Totals | **Subtotal (excl. tax)**, **Tax** (append VAT/GST when known), **Total (incl. tax)**, **Amount due** | Bare "Total" next to a subtotal; unstated tax basis | Invoice must show amounts charged, tax amount and total; explicit basis avoids ambiguity. `[GOV.UK Invoices]` `[HMRC VAT Invoice]` `(wording inference)` |
| Evidence | **Source: page 2** link; **Why this value**; **Matched on page 2** in search | "Provenance", "citation", standalone "Evidence" button | Explanations should link outputs to the source data; plain language beats jargon. `[HAX G11]` `[PAIR]` `[NN/g Errors]` `(inference)` |
| Review status | **Needs review**, **In review**, **Approved**, **Auto-approved** | "Done", "Processed", "Success" for review state | Badges should be 1–2 words; use past tense for resulting statuses. `[Polaris Badge]` |
| Duplicate | **Possible duplicate** + matched fields + `View existing invoice` | "Duplicate" unless exact or human-confirmed | Xero alerts to "potential duplicates" using contact, reference and amount. `[Xero Nov 2024]` `[Xero Duplicate Review]` |

### 2.2 Numbers, currency & dates

- Format numbers/currency by locale with `Intl.NumberFormat`; attach the ISO 4217 code where a symbol alone is ambiguous (`$` can mean USD, CAD, AUD…). `[W3C i18n Numbers]` `[Polaris Currency]`
- Show the code once in the column header (`Amount (USD)`) when every row shares a currency; repeat the code on detail totals and whenever multiple currencies can appear. `[W3C i18n Numbers]` `[Polaris Currency]` `(inference)`
- Right-align amounts and quantities and their headers; use tabular numerals and fixed decimals per column; do not round unit prices to 2 decimals if the source needs 4. `[Polaris Table]` `[Polaris Number]` `(unit-price precision is inference)`
- Keep raw numeric values for sorting/calculation and format only at render; show negatives with a minus sign (or accounting parentheses) and never colour alone. `[Polaris Number]` `[WCAG 1.4.1]` `(inference)`
- Display dates as `27 Mar 2026` in tables and `27 March 2026` in detail; keep ISO `2026-03-27` for API/export; avoid all-numeric displays such as `03/04/2026`. `[GOV.UK Dates]` `[W3C Datetime]` `(table/detail split is inference)`
- When correcting a date copied from a document, use Day/Month/Year fields or a visible format hint; if a due date is derived from payment terms, label it `calculated`. `[GOV.UK Dates]` `(inference)`

### 2.3 Confidence display & thresholds

- Normalise scores to 0–100 and show whole percent with a word: `92% · High confidence`, `61% · Check this`; keep raw 0–1 decimals only in operator/diagnostic views. `[AWS Textract]` `[PAIR]` `(format inference)`
- Always pair confidence with its consequence: `Below your 80% review threshold → sent to review`; never show a percent without saying what the analyst should do. `[AWS Textract Features]` `[PAIR]` `(inference)`
- Prefer buckets with explicit actions (`High — accept`, `Check — verify against source`) over a bare number; PAIR warns numeric confidence is often misunderstood. `[PAIR]`
- Set thresholds per consequence (amount, tax, bank details stricter than description) and show the current threshold in Settings and the field tooltip. `[AWS Textract Features]` `[PAIR]` `(field mapping is inference)`
- Use confidence to route attention, not certify truth: "Confidence estimates how likely the extracted value is correct; it does not prove it." `[PAIR]` `[AWS Textract]` `(copy inference)`
- On flagged fields show the local reason and link: `Low confidence (61%) · Check page 2` or `Tax doesn't add up`; clicking opens the viewer at the bbox. `[HAX G11]` `[PAIR]` `(inference)`
- Keep confidence visible on flagged fields and in detail; do not decorate every row or cell with a chip. `[PAIR]` `(inference)`

### 2.4 Severity, status & duplicate wording

- `Error` blocks approval, `Warning` needs review, `Info` is context only; give each a text label, icon and distinct style, never colour alone. `[Atlassian Message]` `[GOV.UK Tag]` `[WCAG 1.4.1]` `(mapping is inference)`
- Warnings must not look like errors; never show a non-blocking warning in error red. `[NN/g Errors]`
- Status badges: 1–2 words, sentence case, past tense for resulting states (`Approved`, `Auto-approved`); `Needs review` is the state label; keep label + tone identical in table, detail, filter and export. `[Polaris Badge]`
- Reserve `Auto-approved` for items that passed all checks without a human; failed rules stay `Needs review` until a person approves. `[Polaris Badge]` `(inference)`
- `Resolve` only when validation re-passes; `Ignore` accepts the finding with a reason and keeps it in history — don't use "Dismiss" for both. `(inference)`
- Use `Possible duplicate` as a warning with matched fields and `View existing invoice`; reserve `Duplicate` for an exact match or a human-confirmed finding. `[Xero Nov 2024]` `[Xero Duplicate Review]`

## 3. Density & table conventions

- Use tables for comparing and acting on many records; use 3–5 one-line KPI cards only for at-a-glance status, each linking to its filtered list. `[NN/g Tables]` `[NN/g Dashboards]` `(count inference)`
- Offer a comfortable default row height plus a compact toggle for queues; keep every interactive target at least 24×24 CSS px. `[Carbon Table]` `[WCAG 2.5.8]`
- Lead with a human-readable identity (`Supplier` then `Invoice number`, or `Acme · INV-1042`), never an internal UUID; put action-driving columns next and related columns adjacent. `[NN/g Tables]`
- Suggested order: identity → status/reason → amount → due date → actions; do not copy a spreadsheet's column order. `[NN/g Tables]` `(inference)`
- Right-align numeric columns and their headers, left-align text/dates/statuses, and align each header with its data. `[Polaris Table]` `[Carbon Table]`
- Use tabular numerals and fixed currency decimals; format values before rendering, not inside the table component. `[Polaris Number]`
- Freeze the header row and first column when scrolling; use light borders, zebra striping or row hover to keep the eye on the row. `[NN/g Tables]`
- Place filters/search directly above the table; show active filters as chips with `Clear all` and an unmistakable filtered state. `[NN/g Tables]` `[Polaris Table]`
- Paginate when tables exceed 50–100 rows; show range and total; let the table collapse to a key-value list on narrow screens. `[Polaris Table]`
- Keep columns to the minimum needed for the task; avoid horizontal scroll and never bury status or reason off-screen. `[Polaris Table]` `(inference)`
- Truncate only long descriptions/names, with an expandable tooltip; never truncate amounts, currency codes, dates, statuses or invoice numbers. `[Carbon Table]` `(inference)`
- Show one or two primary row actions inline; put the rest in an overflow menu that is always visible to keyboard/AT, not hover-only. `[NN/g Tables]` `[Carbon Table]`
- Batch bar: checkboxes, selection count, `Select all 12`, `Approve 3 invoices`, `Export 3`, `Clear selection`, plus Undo for reversible batches. `[Carbon Table]` `[NN/g Bulk Actions]` `[NN/g Confirmation]`
- Edit in a nonmodal side panel or split view so the source and adjacent rows stay visible; use progressive disclosure for raw text, JSON, logs and architecture detail. `[NN/g Tables]` `[NN/g Disclosure]`

## 4. Microcopy rules

Rules apply to analyst-facing copy; keep raw technical strings inside expandable operator detail. `(inference)` `[NN/g Errors]`

**Buttons**
- Verb + object, sentence case: `Approve invoice`, `Save correction`, `Reprocess document`, `Export CSV`, `Retry job`; never bare `Submit`, `OK`, `Go` or `Yes`. `[GOV.UK Buttons]` `[NN/g Confirmation]`
- One primary button per view/region; use destructive styling only for irreversible actions, and make the label name what will be removed. `[GOV.UK Buttons]` `[NN/g Confirmation]`
- On activation show progress in the label/status (`Approving…`) and block double-submit; don't rely on a disabled button alone. `[GOV.UK Buttons]` `[NN/g Progress]`
- Avoid disabled buttons where possible; if one is necessary, put the unmet requirement beside it (`Add an invoice number to approve`). `[GOV.UK Buttons]` `[WCAG 3.3.3]` `(example inference)`

**Errors**
- Field error = what's wrong + how to fix, matched to the label: `Due date must be on or after the invoice date (27 Mar 2026)`; no `Invalid input`, `Error 422`, `An error occurred`, `Please` or `Sorry`. `[GOV.UK Errors]` `[NN/g Errors]`
- On a failed save/approve, show an error summary at the top with links to each field and matching inline messages; move focus to the summary. `[GOV.UK Summary]` `[WCAG 3.3.1]`
- Validate after the field is completed or the action submitted — not while typing the first characters or merely tabbing through an empty field. `[NN/g Errors]`
- Preserve every value the analyst typed after an error; never clear the form or require re-entry. `[GOV.UK Errors]` `[NN/g Errors]`
- Processing failure copy: `Couldn't save your correction — the local service didn't respond. Your edit is still here. Try again.` `[NN/g Errors]` `(example inference)`
- Rule failure copy shows expected vs actual: `Line total is $1,200.00, but Qty × Unit price is $1,210.00. Check the unit price.` `[NN/g Errors]` `[HAX G11]` `(example inference)`

**Empty, loading & success**
- Empty state = why it's empty + one primary action: `No documents yet` → `Upload invoice`; `No documents match these filters` → `Clear filters`. `[Polaris Empty]`
- Under ~1 s, don't flash a loader; after ~1 s show a working state; for operations likely >10 s show stage or percent-done. `[NN/g Response]` `[NN/g Progress]`
- Use skeleton rows for initial table loading, not a full-page spinner; keep headers and filters stable. `[Carbon Table]`
- SSE progress names stages in order (`Uploaded → Text extracted → Fields validated → Rules checked`), marks done/current/pending and announces stage changes, not every tick. `[NN/g Progress]` `[WCAG 4.1.3]` `(inference)`
- Never fake or stall a percentage; if total work is unknown, show steps completed (`Stage 2 of 4`) or a running count. `[NN/g Progress]`
- Search status uses human units: `14 results · 0.18 s`, not `took_ms: 182.4`; label modes `Keyword`, `Semantic (meaning)`, `Hybrid` with one-line hints. `[NN/g Errors]` `(inference)`
- Success states report result + next step (`Invoice INV-1042 approved. 2 warnings were ignored.` + `Review next invoice`) and persist until navigation or dismissal. `[Polaris Banner]` `[WCAG 4.1.3]` `(wording inference)`

**Confirmations & undo**
- Confirm only irreversible/high-impact actions (delete all documents, reset demo data); use Undo for approve, ignore, resolve, retry and other reversible steps. `[NN/g Confirmation]` `[WCAG 3.3.4]`
- Dialog title and buttons name object + consequence: `Delete 12 documents?` with `Delete 12 documents` / `Keep documents`; never `Are you sure?`, `Yes`, `No` or `OK`; no default Yes. `[NN/g Confirmation]`
- Reserve type-to-confirm (`type DELETE`) for the rarest destructive action; don't spend that friction on normal review. `[NN/g Confirmation]`
- After undoable actions show an Undo bar naming the action (`Finding ignored · Undo`) long enough to act. `[NN/g Confirmation]` `[NN/g Bulk Actions]`

**Demo mode**
- Put a persistent neutral banner above the page title on every route: `Demo data — no live invoices are processed. Changes are stored only in this browser.` with `Reset demo data` and optional `Load sample invoice`. `[GOV.UK Banner]` `[Polaris Banner]` `(copy inference)`
- Use info/neutral tone and no dismiss in demo mode; mark demo exports and audit rows `DEMO` so reviewers can't mistake them for live records. `[Atlassian Message]` `(inference)`

**Confidence explanations**
- Under a flagged field, one line: `61% confidence · Below your 80% review threshold · Check page 2`. `[PAIR]` `[AWS Textract Features]` `(copy inference)`
- Explain confidence in plain words on hover/focus or a `How confidence works` link: "How sure extraction is, based on image clarity and match to the document — not a guarantee." `[PAIR]` `[AWS Textract]` `(copy inference)`
- Offer `Why this value?` with page, bbox highlight, extraction method and threshold; put raw model output behind an operator-only disclosure. `[HAX G11]` `[PAIR]`

## 5. Accessibility (WCAG 2.2 AA)

Conformance target: WCAG 2.2 AA `[WCAG 2.2]`; each `[WCAG n.n.n]` citation resolves to the W3C Understanding page.

- Every edit field keeps a visible, programmatically associated label (not placeholder-only); put format hints before the field and link them with `aria-describedby`. `[WCAG 3.3.2]` `[GOV.UK Errors]`
- Detected input errors are described in text and tied to the field (`aria-invalid`, `aria-describedby`) with icon/border cues; never colour alone. `[WCAG 3.3.1]` `[WCAG 1.4.1]`
- Where a correction is known, put it in the message (`Enter an amount greater than 0`); match the inline text and error-summary text. `[WCAG 3.3.3]` `[GOV.UK Errors]`
- On failed save/approve, the error summary receives focus; links move focus to the invalid field; keep user input. `[GOV.UK Summary]`
- Announce async results (save, approval, search count, upload stage) via a pre-existing live region: `role="status"`/polite by default, `role="alert"` only for urgent blocking errors. `[WCAG 4.1.3]` `(implementation inference)`
- Give progress indicators an accessible name stating task and stage; throttle live updates to stage changes. `[Material Loading]` `[WCAG 4.1.3]` `(inference)`
- Queue navigation: opening a document moves focus to its heading; returning restores focus to the originating row; focus is always visible. `[WCAG 2.4.7]` `[APG Keyboard]`
- Sticky headers, action bars, snackbars and shortcut hints must never hide the focused row, field or button. `[WCAG 2.4.11]`
- `j`/`k`/Enter shortcuts: provide an off switch or remapping, or make them active only while the queue has focus; never fire inside inputs; list them in a help popover. `[WCAG 2.1.4]`
- Make the queue a composite list: one Tab stop for the queue, arrow keys move rows, Enter opens, Tab exits; don't steal focus when rows update. `[APG Keyboard]` `(inference)`
- Text contrast ≥4.5:1 (large text ≥3:1); UI components, focus indicators and chart marks ≥3:1. `[WCAG 1.4.3]` `[WCAG 1.4.11]`
- Status, severity, confidence and diff marks always carry text/icon; show deltas with `+`/`−` as well as colour. `[WCAG 1.4.1]` `[GOV.UK Tag]`
- Pointer targets ≥24×24 CSS px; checkboxes, chips, bbox handles and close buttons included. `[WCAG 2.5.8]`
- Make high-impact/financial actions reversible, checked or confirmed; apply this to bulk approve, delete and reset even where SC 3.3.4's formal scope is legal/financial transactions. `[WCAG 3.3.4]` `(scope note inference)`
- Bbox highlights are visual enhancement only: each field's accessible description includes value, confidence and source page (`$1,210.00 · 61% confidence · Source: page 2`). `[WCAG 1.3.1]` `[HAX G11]` `(inference)`

## 6. Rejected anti-patterns

| Reject | Why | Evidence |
|---|---|---|
| `Submit` / `OK` / `Yes` / "Are you sure?" | Vague; trains click-through; no consequence shown | `[GOV.UK Buttons]` `[NN/g Confirmation]` |
| Confirmation on every approve/ignore/resolve | Alarm fatigue weakens the dialogs that matter | `[NN/g Confirmation]` |
| Clearing fields after a validation error | Destroys input and forces re-entry | `[GOV.UK Errors]` `[NN/g Errors]` |
| Raw `0.734` confidence as primary UI; colour-only dot | False precision; excludes colour-blind users | `[PAIR]` `[WCAG 1.4.1]` |
| One red "Error" style for warnings/info | Collapses severity; warnings are not errors | `[NN/g Errors]` `[Atlassian Message]` |
| "Duplicate" for a heuristic match | Accuses before evidence; hides uncertainty | `[Xero Nov 2024]` |
| Placeholder-only labels; red border as only error cue | Label vanishes; inaccessible error state | `[WCAG 3.3.2]` `[WCAG 3.3.1]` |
| Deep-edit modal covering document or table | Blocks comparison with source and adjacent rows | `[NN/g Tables]` |
| Icon-only filters with no active state; "No data" empty state | Users can't tell empty vs filtered vs failed | `[NN/g Tables]` `[Polaris Empty]` |
| Truncating amounts, dates, statuses or invoice numbers | Breaks comparison and audit | `[Carbon Table]` `(inference)` |
| Always-on `j`/`k`; focus-stealing auto-advance; hover-only actions | Accidental actions, keyboard traps, hidden controls | `[WCAG 2.1.4]` `[APG Keyboard]` `[NN/g Tables]` |
| Analyst-facing `took_ms`, `bbox`, `embedding`, `SSE`; dismissible or red demo banner | Jargon blocks comprehension; demo data mistaken for live | `[NN/g Errors]` `[Polaris Banner]` `(inference)` |
| Wall of equal KPI cards with no next action; static "Loading…" | No priority or path to act; looks stuck | `[NN/g Dashboards]` `[NN/g Progress]` |

## Sources

**Nielsen Norman Group**
- `[NN/g Tables]` https://www.nngroup.com/articles/data-tables/ · `[NN/g Confirmation]` https://www.nngroup.com/articles/confirmation-dialog/
- `[NN/g Errors]` https://www.nngroup.com/articles/error-message-guidelines/ · `[NN/g Progress]` https://www.nngroup.com/articles/progress-indicators/
- `[NN/g Response]` https://www.nngroup.com/articles/response-times-3-important-limits/ · `[NN/g Dashboards]` https://www.nngroup.com/articles/dashboards-preattentive/
- `[NN/g Disclosure]` https://www.nngroup.com/articles/progressive-disclosure/ · `[NN/g Bulk Actions]` https://www.nngroup.com/videos/bulk-actions-design-guidelines/

**GOV.UK Design System / HMRC**
- `[GOV.UK Errors]` https://design-system.service.gov.uk/components/error-message/ · `[GOV.UK Summary]` https://design-system.service.gov.uk/components/error-summary/
- `[GOV.UK Buttons]` https://design-system.service.gov.uk/components/button/ · `[GOV.UK Dates]` https://design-system.service.gov.uk/patterns/dates/
- `[GOV.UK Tag]` https://design-system.service.gov.uk/components/tag/ · `[GOV.UK Banner]` https://design-system.service.gov.uk/components/notification-banner/
- `[GOV.UK Invoices]` https://www.gov.uk/invoicing-and-taking-payment-from-customers/invoices-what-they-must-include · `[HMRC VAT Invoice]` https://www.gov.uk/hmrc-internal-manuals/vat-trader-records/vatrec5010

**W3C / WAI**
- `[WCAG 2.2]` https://www.w3.org/TR/WCAG22/
- `[WCAG n.n.n]` Understanding pages, base `https://www.w3.org/WAI/WCAG22/Understanding/` — slugs: 1.3.1 `info-and-relationships` · 1.4.1 `use-of-color` · 1.4.3 `contrast-minimum` · 1.4.11 `non-text-contrast` · 2.1.4 `character-key-shortcuts` · 2.4.7 `focus-visible` · 2.4.11 `focus-not-obscured-minimum` (`.html`)
- Slugs continued: 2.5.8 `target-size-minimum` · 3.3.1 `error-identification` · 3.3.2 `labels-or-instructions` · 3.3.3 `error-suggestion` · 3.3.4 `error-prevention-legal-financial-data` · 4.1.3 `status-messages` (`.html`)
- `[APG Keyboard]` https://www.w3.org/WAI/ARIA/apg/practices/keyboard-interface/ · `[W3C i18n Numbers]` https://www.w3.org/International/questions/qa-number-format
- `[W3C Datetime]` https://www.w3.org/TR/NOTE-datetime · `[Material Loading]` https://m3.material.io/components/loading-indicator/accessibility

**Design systems, AI-UX and AP practice**
- `[Polaris Table]` https://polaris.shopify.com/components/lists-and-tables/data-table · `[Polaris Number]` https://shopify.dev/docs/api/app-home/latest/web-components/typography-and-content/number
- `[Polaris Empty]` https://shopify.dev/docs/api/app-home/latest/web-components/feedback-and-status-indicators/empty-state · `[Polaris Badge]` https://shopify.dev/docs/api/app-home/latest/web-components/feedback-and-status-indicators/badge
- `[Polaris Banner]` https://shopify.dev/docs/api/app-home/latest/web-components/feedback-and-status-indicators/banner · `[Polaris Currency]` https://shopify.dev/docs/storefronts/themes/pricing-payments/currency-formatting
- `[Carbon Table]` https://carbondesignsystem.com/components/data-table/usage/ · `[Atlassian Message]` https://atlassian.design/components/section-message/usage
- `[PAIR]` https://pair.withgoogle.com/chapter/explainability-trust/ · `[HAX G11]` https://www.microsoft.com/en-us/haxtoolkit/guideline/make-clear-why-the-system-did-what-it-did/
- `[AWS Textract]` https://docs.aws.amazon.com/textract/latest/dg/insights-confidence-score-best-practice.html · `[AWS Textract Features]` https://aws.amazon.com/textract/features/
- `[Xero Nov 2024]` https://blog.xero.com/us/product-updates/whats-new-in-xero-november-2024/ · `[Xero Duplicate Review]` https://central.xero.com/s/article/Review-duplicate-bills-or-credit-notes
- `[Xero Contacts]` https://central.xero.com/s/article/Contact-groups-in-Xero · `[QuickBooks AP]` https://quickbooks.intuit.com/au/glossary/accounts-payable/
