# Extraction succeeded vs processing failed — Research Note

**Scope:** presentation and copy only, in `apps/web` (document detail, findings panel, review queue preview).
**Reviewed:** `DocumentDetailPage.tsx`, `document-detail/FindingsPanel.tsx`, `document-detail/ProcessingPanel.tsx`,
`ReviewQueuePage.tsx`, `dashboard/helpers.ts`, `StatusBadge.tsx`, `SeverityBadge.tsx`, demo snapshot,
`ledgerlens/pipeline/findings.py`, `ledgerlens/pipeline/validate.py`.

**What is actually true in the product (ground truth):**
- Extraction finishes normally and the document becomes `completed` with its extracted data. Then validation
  rules run; any **open** finding whose rule `blocks_auto_approval` sets `needs_review`
  (`findings.py:12-13`, `findings.py:172`). That is a review state, not a failure.
- `blocks_auto_approval` is a property of the **rule**, independent of severity: `CURRENCY_MISSING`,
  `LINE_ITEM_MATH`, `INCOMPLETE_TOTALS`, `POSSIBLE_DUPLICATE`, `LOW_CONFIDENCE_FIELD`, `LOW_OCR_QUALITY`,
  `UNREADABLE_PAGES` are `warning` severity and still block (`validate.py:46-84`). So "Warning" does not mean
  "does not block", and "Error" is a mismatch category, not "processing failed".
- Hard failures are a separate state: status `failed` renders `FailedPanel` (`ProcessingPanel.tsx:115-143`,
  `data-testid="document-detail-failed"`, "Reprocess the document to try again."). Those stay unchanged.
- Demo snapshot: 4 `completed` + `needs_review` documents with open blocking findings (`DUPLICATE_INVOICE` ×2,
  `CROSS_DOC_MISMATCH`, `NO_EXTRACTION` on `incomplete_slip.pdf`). `incomplete_slip.pdf` is `completed` with an
  empty extraction result, so the banner must not promise that invoice fields were found.

## Viewers and the question each brings to a Completed + Needs review document

| Viewer | Question at that moment | What the screen must answer first |
|---|---|---|
| Interviewer scanning the Pages demo (e.g. `incomplete_slip.pdf` in review queue / document detail) | "Did processing fail here, or is this the designed human-check step? Is the demo broken?" | One glanceable statement that the pipeline finished and the product deliberately stops for confirmation; no failure/red language describing the extraction. |
| End user who just uploaded their own invoice, sees Completed + amber Needs review + red Error + "Blocks approval" | (1) Did it fail? (2) Is my data usable? (3) What do I do? (4) What is blocking approval? | (1) extraction finished, this is not a processing failure; (2) extracted data is shown on the page; (3) review the findings and resolve or ignore each; (4) the open findings marked "Needs confirmation to approve" hold approval. |

## Current strings/styling that mislead

| Current string / style | Where | Why it misleads |
|---|---|---|
| Amber badge "Needs review" rendered right after green "Completed" | `StatusBadge.tsx:117-118` (after `statusMeta("completed")` at `:61-62`), used at `DocumentDetailPage.tsx:574-579`, `ReviewQueuePage.tsx:296-301` | Next to the word "review" with no explanation, amber reads as a warning that processing went wrong. Semantics are right; the page gives no context. |
| Red "Error" severity badge on a finding | `SeverityBadge.tsx:25-26` (doc comment `:38-41`: "Error (blocks approval, danger)") | Looks like the document errored. It is a severity label for one mismatch, and can coexist with a green "Completed". |
| "Blocks approval" | `FindingsPanel.tsx:162-164`, `ReviewQueuePage.tsx:397-399` | "Blocks" sounds like the process stopped/failed; does not say the user can clear it by resolving or ignoring. |
| "Resolve or ignore {N} blocking finding(s) to approve." | `DocumentDetailPage.tsx:612-621` | "blocking finding(s)" is jargon; arriving under a red "Error" badge it reads as an error cause. |
| "Open findings block approval" / "Resolve or ignore the open blocking findings first." | `ReviewQueuePage.tsx:195-200`, `:416-424` | Same "blocked" framing, in toast and preview hint; duplicates the failure impression. |
| "Open findings" heading with no context | `ReviewQueuePage.tsx:372-378` | Lists red "Error" rows under a "Completed" doc without saying these are validation checks on extracted data. |
| Severity meaning undocumented | `FindingsPanel.tsx:156-164` | Nothing explains that Error/Warning/Info is the mismatch category, not failure status, and that a Warning can also hold approval. |
| `NO_EXTRACTION` on completed doc | demo snapshot `incomplete_slip.pdf`; message "Document type 'other' has no extractable invoice fields" | A completed doc with empty fields and a red "Error" looks like a failed job; it is a validation outcome needing a human decision (ignore/resolve). |

## Copy pattern per question

- **Did it fail?** Put the negation next to the status, not in a tooltip: banner title "Extraction completed",
  body "…This is not a processing failure: extraction finished and its result is shown on this page."
  Keep "Completed", "Failed", and `ProcessingPanel`/`FailedPanel` exactly as they are.
- **Is my data usable?** Say what is on the page ("its result is shown on this page", the extraction fields below)
  without claiming correctness. The finding message and Expected/Actual still carry the specific issue.
- **What must I do?** One explicit next step: "Review them on the Findings tab: resolve or ignore each check to
  approve." Row actions stay "Resolve finding" / "Ignore finding".
- **What's blocking?** Rename the row tag to **"Needs confirmation to approve"** and define it once at the top of
  the findings panel: "Validation checks on the extracted data — extraction succeeded, so an open finding is not
  a processing error. Severity (Error, Warning, Info) describes the mismatch; any open finding marked 'Needs
  confirmation to approve' holds approval until you resolve or ignore it (a Warning can too)."
- **Approve hint:** "N finding(s) need confirmation before you can approve." (count = open blocking findings).
- **Review queue preview:** heading "Findings to confirm" + one-line context ("Validation checks on the extracted
  data — extraction finished, so these are not processing errors."), row tag "Needs confirmation to approve",
  blocked hint "N finding(s) need confirmation before you can approve — resolve or ignore each one above.",
  conflict toast title "Findings need confirmation before approval" / description "Resolve or ignore the open
  findings first."
- **Empty findings:** keep title "No findings"; description "All validation checks passed for this record."

## Format and density decisions

- **Banner:** one calm info-tinted strip (`border-info/30 bg-info-soft`), success `CheckCircle2` icon, title + two
  short sentences + muted action line, placed directly under the page header before the action buttons. Uses
  `role="status"` and `data-testid="extraction-complete-banner"`; shown only when status is `completed`,
  `needs_review` is true, and `openBlockingCount > 0` for the selected record. Failed and processing docs never
  show it. The existing approve hint stays as the short aria-describedby explanation.
- **Findings panel:** one muted context strip above the list (only when findings exist), plus the renamed row tag.
  No new colour, no severity rename, no dialog change.
- **Review queue:** only heading, one context line, row tag, blocked hint and the 409 toast are reworded; layout and
  keyboard shortcuts untouched. This is the same wording as the detail page so the demo and the live app agree.
- **Dashboard: no change (restraint).** The Needs review KPI helper already reads "N documents waiting for review"
  (`dashboard/helpers.ts:96-108`) and the Open findings helper lists severity counts without red error framing
  (`dashboard/helpers.ts:67-77`); "Open findings" also matches the existing Documents filter chip
  (`documents/helpers.ts`, filter `has_findings` label "Open findings"). Adding a third clause to a KPI sublabel
  would be noise.
- **Left alone:** `StatusBadge` labels/tones, `SeverityBadge` taxonomy (Error / Warning / Info), backend,
  demo snapshot data, auth and demo-mode behavior, all blocking/approval logic.

## Verification

- Unit tests: extend `document-detail/DocumentDetailPage.test.tsx` (banner present with copy, absent when no
  blocking findings / failed, findings context + new tag, new approve hint) and `review/ReviewQueuePage.test.tsx`
  (new heading/context/tag/hint/toast copy). Dashboard helper tests unchanged.
- E2E/walkthrough string assertions inside `apps/web` (`e2e/live.spec.ts`, `e2e/demo.spec.ts`,
  `scripts/walkthrough.mjs`) updated to the new copy so they do not reference removed strings.
- Commands: `npm run typecheck`; targeted `vitest run` for document-detail, review-queue, dashboard helper suites.
