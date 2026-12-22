/**
 * Pure helpers for the Review queue page (Plan 5):
 * - queue query params
 * - roving-listbox keyboard navigation (j/k, Enter, a, ?)
 * - finding ordering + summary for list/preview
 * - selection hand-off after approving an invoice
 */
import type { DocumentListParams, DocumentSummary, Finding } from "../../types";
import { reviewStatusLabel, ruleLabel } from "../../lib/domain";

export const REVIEW_QUEUE_LIMIT = 100;

/** Query params for the review queue: oldest completed documents needing a person. */
export function buildReviewQueueParams(docType: string): DocumentListParams {
  const params: DocumentListParams = {
    status: "completed",
    needs_review: true,
    limit: REVIEW_QUEUE_LIMIT,
    sort: "created_at",
    order: "asc",
  };
  const trimmed = docType.trim();
  if (trimmed) params.doc_type = trimmed;
  return params;
}

// ---------------------------------------------------------------------------
// Keyboard shortcuts
// ---------------------------------------------------------------------------

/** Minimal keyboard event shape so the guard is easy to unit test. */
export interface QueueShortcutEvent {
  key: string;
  metaKey?: boolean;
  ctrlKey?: boolean;
  altKey?: boolean;
  shiftKey?: boolean;
  target?: EventTarget | null;
}

const INTERACTIVE_SELECTOR = [
  "input",
  "textarea",
  "select",
  "button",
  "a[href]",
  "[contenteditable='true']",
  "[contenteditable='']",
  "[role='textbox']",
  "[role='combobox']",
  "[role='searchbox']",
  "[role='dialog']",
].join(", ");

/**
 * Shortcuts are focus-scoped to the queue list and never fire inside form
 * controls, links/buttons (Enter must still activate them), dialogs, or with
 * Ctrl/Cmd/Alt held (RESEARCH.md §5, WCAG 2.1.4).
 */
export function shouldHandleQueueShortcut(
  event: QueueShortcutEvent,
  target: EventTarget | null = event.target ?? null,
): boolean {
  if (event.metaKey || event.ctrlKey || event.altKey) return false;
  if (target instanceof Element) {
    if (target.closest(INTERACTIVE_SELECTOR)) return false;
    const html = target as HTMLElement;
    if (html.isContentEditable) return false;
  } else if (target && typeof (target as Node).nodeType === "number" && (target as Node).nodeType === 3) {
    // Text node target: walk up to its parent element.
    const parent = (target as Node).parentElement;
    if (parent?.closest(INTERACTIVE_SELECTOR)) return false;
  }
  return true;
}

/**
 * Next selected index for j/k (ArrowDown/ArrowUp). Clamps at both ends; when
 * nothing is selected (-1) both directions land on the first row. Returns -1
 * for an empty queue.
 */
export function nextRowIndex(current: number, count: number, delta: number): number {
  const total = Number.isFinite(count) ? Math.max(0, Math.floor(count)) : 0;
  if (total === 0) return -1;
  const step = Number.isFinite(delta) ? Math.trunc(delta) : 0;
  if (!Number.isFinite(current) || current < 0) return 0;
  const base = Math.min(Math.floor(current), total - 1);
  return Math.max(0, Math.min(total - 1, base + step));
}

export interface ShortcutHelpItem {
  keys: readonly string[];
  label: string;
}

export const QUEUE_SHORTCUTS: readonly ShortcutHelpItem[] = [
  { keys: ["j", "↓"], label: "Move down the queue" },
  { keys: ["k", "↑"], label: "Move up the queue" },
  { keys: ["Enter"], label: "Open the selected document" },
  { keys: ["a"], label: "Approve the selected invoice" },
  { keys: ["?"], label: "Show or hide this shortcut list" },
  { keys: ["Esc"], label: "Close this dialog" },
];

export const QUEUE_SHORTCUT_HINT = "j / k move · Enter open · a approve · ? shortcuts";
export const QUEUE_SHORTCUTS_NOTE = "Shortcuts work while the queue is focused.";

// ---------------------------------------------------------------------------
// Findings
// ---------------------------------------------------------------------------

const SEVERITY_RANK: Readonly<Record<string, number>> = { error: 0, warning: 1, info: 2 };

export function isOpenFinding(finding: Pick<Finding, "status">): boolean {
  return (finding.status ?? "").trim().toLowerCase() === "open";
}

/**
 * Open findings ordered for action: blocking first, then error → warning →
 * info, then by id for a stable order.
 */
export function sortOpenFindings(findings: readonly Finding[]): Finding[] {
  return findings
    .filter(isOpenFinding)
    .slice()
    .sort((a, b) => {
      const blockingDelta =
        Number(Boolean(b.blocks_auto_approval)) - Number(Boolean(a.blocks_auto_approval));
      if (blockingDelta !== 0) return blockingDelta;
      const severityDelta =
        (SEVERITY_RANK[(a.severity ?? "").trim().toLowerCase()] ?? 3) -
        (SEVERITY_RANK[(b.severity ?? "").trim().toLowerCase()] ?? 3);
      if (severityDelta !== 0) return severityDelta;
      return a.id - b.id;
    });
}

export interface FindingsSummary {
  /** Number of open findings. */
  open: number;
  /** Open findings that block approval. */
  blocking: number;
  errors: number;
  warnings: number;
  infos: number;
  /** Highest-priority open finding (null when none). */
  top: Finding | null;
  /** Plain rule label for the top finding, e.g. "Total doesn't add up". */
  topLabel: string | null;
}

export function summarizeFindings(findings: readonly Finding[]): FindingsSummary {
  const open = sortOpenFindings(findings);
  let blocking = 0;
  let errors = 0;
  let warnings = 0;
  let infos = 0;
  for (const finding of open) {
    if (finding.blocks_auto_approval) blocking += 1;
    const severity = (finding.severity ?? "").trim().toLowerCase();
    if (severity === "error") errors += 1;
    else if (severity === "warning") warnings += 1;
    else if (severity === "info") infos += 1;
  }
  const top = open[0] ?? null;
  return {
    open: open.length,
    blocking,
    errors,
    warnings,
    infos,
    top,
    topLabel: top ? ruleLabel(top.rule_code) : null,
  };
}

export interface FindingComparison {
  expected: string | null;
  actual: string | null;
}

/** Trimmed expected/actual values for a finding (null when absent/blank). */
export function findingComparison(
  finding: Pick<Finding, "expected" | "actual">,
): FindingComparison {
  const clean = (value: string | null | undefined): string | null => {
    const trimmed = (value ?? "").trim();
    return trimmed ? trimmed : null;
  };
  return { expected: clean(finding.expected), actual: clean(finding.actual) };
}

/** Confidence for a key field (0..1), or null when the extraction has none. */
export function confidenceScore(
  confidence: Record<string, number> | null | undefined,
  field: string,
): number | null {
  const value = confidence?.[field];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

// ---------------------------------------------------------------------------
// Queue labels & selection
// ---------------------------------------------------------------------------

/** Short plain reason a row is in the queue ("Possible duplicate", "Needs review"). */
export function reviewReason(
  doc: Pick<DocumentSummary, "is_near_duplicate" | "needs_review" | "review_status">,
): string {
  if (doc.is_near_duplicate) return "Possible duplicate";
  if (doc.needs_review) return "Needs review";
  return reviewStatusLabel(doc.review_status);
}

/**
 * Which row to select after `removedId` leaves the queue: the row that takes
 * its place (or the new last row), or null when the queue is now empty.
 */
export function nextSelectedAfterRemoval(
  ids: readonly string[],
  removedId: string,
): string | null {
  const index = ids.indexOf(removedId);
  const remaining = ids.filter((id) => id !== removedId);
  if (remaining.length === 0) return null;
  if (index < 0) return remaining[0] ?? null;
  return remaining[Math.min(index, remaining.length - 1)] ?? null;
}
