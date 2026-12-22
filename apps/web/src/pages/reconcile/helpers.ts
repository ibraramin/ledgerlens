import type { BadgeTone } from "../../components/ui";
import type {
  DocumentSummary,
  ReconciliationFieldResult,
  ReconciliationLineItemPair,
  ReconciliationLineItemResults,
} from "../../types";
import { fieldLabel, reconciliationStatusLabel } from "../../lib/domain";

export interface ReconciliationStatusDisplay {
  label: string;
  tone: BadgeTone;
}

/** Label + badge tone for a reconciliation status (one vocabulary everywhere). */
export function formatReconciliationStatus(
  status: string | null | undefined,
): ReconciliationStatusDisplay {
  const key = (status ?? "").trim().toLowerCase();
  const tone: BadgeTone =
    key === "matched"
      ? "success"
      : key === "partial"
        ? "warning"
        : key === "mismatched" || key === "error"
          ? "danger"
          : "neutral";
  return { label: reconciliationStatusLabel(status), tone };
}

const MATCH_METHOD_LABELS: Readonly<Record<string, string>> = {
  exact: "Identical",
  tolerance: "Within tolerance",
  normalized: "Normalized match",
  fuzzy: "Fuzzy match",
  both_missing: "Both empty",
  missing: "Missing on one side",
};

const MISMATCH_METHOD_LABELS: Readonly<Record<string, string>> = {
  exact: "Values differ",
  tolerance: "Outside tolerance",
  normalized: "Different after normalization",
  fuzzy: "Not similar",
  both_missing: "Both empty",
  missing: "Missing on one side",
};

/**
 * Humanize the backend comparison method without exposing snake_case codes.
 * On mismatches the wording describes the outcome (e.g. "Outside tolerance")
 * so a failed comparison never reads like a match.
 */
export function humanizeMethod(
  method: string | null | undefined,
  status?: string | null,
): string {
  if (!method) return "—";
  const key = method.trim().toLowerCase();
  const mismatch = (status ?? "").trim().toLowerCase() === "mismatch";
  const known = (mismatch ? MISMATCH_METHOD_LABELS : MATCH_METHOD_LABELS)[key];
  if (known) return known;
  const text = key.replace(/[_-]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Display a nullable extracted value without losing the "missing" cue. */
export function displayValue(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const text = String(value).trim();
  return text.length > 0 ? text : "—";
}

function cleanNumeric(value: string): string {
  if (!/^-?\d+\.\d+$/.test(value)) return value;
  if (!/\.\d{4}$/.test(value)) return value;
  const trimmed = value.replace(/0+$/, "").replace(/\.$/, "");
  return trimmed.length > 0 ? trimmed : "0";
}

const FOUR_DECIMAL_FIELDS = new Set(["quantity", "unit_price", "tax_rate"]);

function lineValue(field: string, value: string | null | undefined): string {
  const text = displayValue(value);
  if (text === "—") return text;
  return FOUR_DECIMAL_FIELDS.has(field) ? cleanNumeric(text) : text;
}

/** Readable "Qty: 2 → 3" sentences for one matched line-item pair. */
export function differenceLines(
  pair: Pick<ReconciliationLineItemPair, "differences">,
): string[] {
  return pair.differences.map((difference) => {
    const label = fieldLabel(difference.field);
    return `${label}: ${lineValue(difference.field, difference.source_value)} → ${lineValue(
      difference.field,
      difference.target_value,
    )}`;
  });
}

/** Mismatches first (stable within each group) so differences are seen before matches. */
export function orderFieldResults(
  results: readonly ReconciliationFieldResult[],
): ReconciliationFieldResult[] {
  const mismatches = results.filter((result) => result.status !== "match");
  const matches = results.filter((result) => result.status === "match");
  return [...mismatches, ...matches];
}

export interface FieldMatchSummary {
  matched: number;
  total: number;
}

export function summarizeFieldResults(
  results: readonly ReconciliationFieldResult[],
): FieldMatchSummary {
  return {
    matched: results.filter((result) => result.status === "match").length,
    total: results.length,
  };
}

export function orderLinePairs(
  pairs: readonly ReconciliationLineItemPair[],
): ReconciliationLineItemPair[] {
  const mismatches = pairs.filter((pair) => pair.status !== "match");
  const matches = pairs.filter((pair) => pair.status === "match");
  return [...mismatches, ...matches];
}

export interface LineItemSummary {
  sourceCount: number;
  targetCount: number;
  matchedCount: number;
  mismatchedCount: number;
  unmatchedSourceCount: number;
  unmatchedTargetCount: number;
  pairs: ReconciliationLineItemPair[];
  unmatchedSource: Array<Record<string, unknown>>;
  unmatchedTarget: Array<Record<string, unknown>>;
  hasAny: boolean;
}

/** Normalize the loosely-typed line_item_results payload into safe display counts. */
export function summarizeLineItems(
  results: Partial<ReconciliationLineItemResults> | null | undefined,
): LineItemSummary {
  const pairs = results?.pairs ?? [];
  const unmatchedSource = results?.unmatched_source ?? [];
  const unmatchedTarget = results?.unmatched_target ?? [];
  const sourceCount = results?.source_count ?? pairs.length + unmatchedSource.length;
  const targetCount = results?.target_count ?? pairs.length + unmatchedTarget.length;
  const matchedCount =
    results?.matched_count ?? pairs.filter((pair) => pair.status === "match").length;
  const mismatchedCount =
    results?.mismatched_count ?? pairs.filter((pair) => pair.status !== "match").length;
  return {
    sourceCount,
    targetCount,
    matchedCount,
    mismatchedCount,
    unmatchedSourceCount: unmatchedSource.length,
    unmatchedTargetCount: unmatchedTarget.length,
    pairs,
    unmatchedSource,
    unmatchedTarget,
    hasAny:
      sourceCount > 0 ||
      targetCount > 0 ||
      pairs.length > 0 ||
      unmatchedSource.length > 0 ||
      unmatchedTarget.length > 0,
  };
}

export function shortId(id: string | null | undefined): string {
  const text = (id ?? "").trim();
  return text ? text.slice(0, 8) : "—";
}

type DocumentIdentity = Pick<DocumentSummary, "supplier_name" | "invoice_number" | "filename">;

/** Lead with a human identity: Supplier · Invoice number, then filename, then short id. */
export function docDisplayName(
  doc: DocumentIdentity | null | undefined,
  fallbackId?: string | null,
): string {
  if (doc) {
    const supplier = doc.supplier_name?.trim() ?? "";
    const invoice = doc.invoice_number?.trim() ?? "";
    const filename = doc.filename?.trim() ?? "";
    if (supplier && invoice) return `${supplier} · ${invoice}`;
    if (supplier) return supplier;
    if (invoice) return invoice;
    if (filename) return filename;
  }
  return fallbackId ? shortId(fallbackId) : "Unknown document";
}

/** Option label for document pickers: `supplier · invoice_number — filename`. */
export function docOptionLabel(doc: DocumentIdentity & { id: string }): string {
  const supplier = doc.supplier_name?.trim() ?? "";
  const invoice = doc.invoice_number?.trim() ?? "";
  const filename = doc.filename?.trim() ?? "";
  const head = [supplier, invoice].filter(Boolean).join(" · ");
  if (head && filename) return `${head} — ${filename}`;
  if (head) return head;
  if (filename) return filename;
  return shortId(doc.id);
}

export interface UnmatchedLineDisplay {
  lineNo: string;
  description: string;
  details: string[];
}

function textValue(value: unknown): string | null {
  if (typeof value === "string") {
    const trimmed = value.trim();
    return trimmed.length > 0 ? trimmed : null;
  }
  if (typeof value === "number" && Number.isFinite(value)) return String(value);
  return null;
}

/** Turn an unmatched line-item record into display fields (line no, description, amounts). */
export function describeUnmatchedLine(item: Record<string, unknown>): UnmatchedLineDisplay {
  const rawLineNo = textValue(item.line_no);
  const lineNo = rawLineNo ? `Line ${rawLineNo}` : "Line";
  const description = textValue(item.description) ?? "No description";
  const details: string[] = [];

  const quantity = textValue(item.quantity);
  if (quantity) details.push(`Qty ${cleanNumeric(quantity)}`);
  const unitPrice = textValue(item.unit_price);
  if (unitPrice) details.push(`Unit price ${cleanNumeric(unitPrice)}`);
  const taxRate = textValue(item.tax_rate);
  if (taxRate) details.push(`Tax rate ${cleanNumeric(taxRate)}`);
  const amount = textValue(item.amount);
  if (amount) details.push(`Line total ${amount}`);

  return { lineNo, description, details };
}

/** Loose UUID-shape check (8-4-4-4-12 hex) for the optional Batch ID field. */
export function isUuid(value: string | null | undefined): boolean {
  if (!value) return false;
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value.trim());
}

/** Parse a record index input: non-negative whole number or null. */
export function parseRecordIndex(value: string): number | null {
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const parsed = Number(trimmed);
  return Number.isSafeInteger(parsed) && parsed >= 0 ? parsed : null;
}

export const RECONCILE_STATUS_FILTERS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "", label: "All results" },
  { value: "matched", label: "Matched" },
  { value: "partial", label: "Partial match" },
  { value: "mismatched", label: "Mismatched" },
  { value: "error", label: "Couldn't compare" },
];

export function normalizeReconcileStatusFilter(value: string | null | undefined): string {
  const normalized = (value ?? "").trim().toLowerCase();
  return normalized === "matched" ||
    normalized === "partial" ||
    normalized === "mismatched" ||
    normalized === "error"
    ? normalized
    : "";
}

export function autoReconcileToastTitle(created: number): string {
  return created === 0 ? "No new matches found" : `+${created} reconciliation(s) created`;
}
