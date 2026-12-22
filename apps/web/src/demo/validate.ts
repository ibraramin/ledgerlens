/**
 * Client-side domain helpers for the demo store.
 *
 * These are deliberately small, documented subsets of the backend logic:
 *
 * - `compareRecords` is a faithful TypeScript port of the reconciliation
 *   engine (`apps/api/ledgerlens/pipeline/reconcile.py`) with the same
 *   tolerances (abs 0.02 / rel 0.001, supplier fuzzy threshold 0.85) so the
 *   demo diff view and `CROSS_DOC_MISMATCH` findings are real comparisons.
 * - The mini re-validator covers five rule codes (`MISSING_REQUIRED_FIELD`,
 *   `TOTAL_MISMATCH`, `SUBTOTAL_MISMATCH`, `LINE_ITEM_MATH`,
 *   `CROSS_DOC_MISMATCH`). Every other rule code from the snapshot
 *   (DUPLICATE_INVOICE, LOW_CONFIDENCE_FIELD, NO_EXTRACTION, ...) is preserved
 *   untouched — it is never auto-resolved by the demo store.
 * - Finding sync follows the backend keep-resolved semantics: open rows are
 *   refreshed, ignored rows stay ignored, manually resolved rows stay resolved,
 *   auto-resolved rows reopen when the rule fires again, and open managed rows
 *   whose rule no longer fires are auto-resolved with the backend marker note.
 */
import type {
  Finding,
  InvoiceData,
  ReconciliationFieldResult,
  ReconciliationLineItemPair,
  ReconciliationLineItemResults,
  ReconciliationOut,
} from "../types";

// ---------------------------------------------------------------------------
// Normalization helpers (mirror pipeline/dedupe.py + normalize.py)
// ---------------------------------------------------------------------------

/** Lowercase alphanumeric key (`normalize_key`). */
export function normalizeKey(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  const text = String(value).toLowerCase();
  let out = "";
  for (const ch of text) {
    if (/[a-z0-9]/.test(ch)) out += ch;
  }
  return out || null;
}

const LEGAL_SUFFIX_RE =
  /(?:limited|ltd|incorporated|inc|llc|llp|corporation|corp|company|gmbh|pvt|private|plc|pte|bhd|sdn|srl|kk|kg)$/;

/** Normalize a supplier name, stripping trailing legal suffixes (`supplier_canonical`). */
export function supplierCanonical(value: string | null | undefined): string {
  let key = normalizeKey(value) ?? "";
  for (let i = 0; i < 2; i += 1) {
    const stripped = key.replace(LEGAL_SUFFIX_RE, "");
    if (stripped === key || stripped.length < 3) break;
    key = stripped;
  }
  return key;
}

/** Sørensen–Dice similarity over character trigrams (0..1). */
export function trigramSimilarity(a: string | null, b: string | null): number {
  if (!a || !b) return 0;
  if (a === b) return 1;
  const paddedA = ` ${a} `;
  const paddedB = ` ${b} `;
  const gramsA = new Set<string>();
  const gramsB = new Set<string>();
  for (let i = 0; i + 3 <= paddedA.length; i += 1) gramsA.add(paddedA.slice(i, i + 3));
  for (let i = 0; i + 3 <= paddedB.length; i += 1) gramsB.add(paddedB.slice(i, i + 3));
  if (!gramsA.size || !gramsB.size) return 0;
  let common = 0;
  for (const gram of gramsA) if (gramsB.has(gram)) common += 1;
  return (2 * common) / (gramsA.size + gramsB.size);
}

export function supplierNamesMatch(
  a: string | null | undefined,
  b: string | null | undefined,
  threshold = 0.85,
): boolean {
  const canonA = supplierCanonical(a);
  const canonB = supplierCanonical(b);
  if (!canonA || !canonB) return false;
  if (canonA === canonB) return true;
  return trigramSimilarity(canonA, canonB) >= threshold;
}

export const VALIDATION_ABS_TOL = 0.02;
export const VALIDATION_REL_TOL = 0.001;
export const SUPPLIER_MATCH_THRESHOLD = 0.85;

/** Parse a finite number from a JSON-ish value; null when not numeric. */
export function toNumber(value: unknown): number | null {
  if (value === null || value === undefined || typeof value === "boolean") return null;
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (!trimmed) return null;
    const parsed = Number(trimmed);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

export function roundTo(value: number, decimals: number): number {
  const factor = 10 ** decimals;
  return Math.round((value + Number.EPSILON) * factor) / factor;
}

function validIsoDate(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return null;
  const date = new Date(`${trimmed}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return null;
  return date.toISOString().slice(0, 10) === trimmed ? trimmed : null;
}

// ---------------------------------------------------------------------------
// Reconciliation comparison (port of pipeline/reconcile.py)
// ---------------------------------------------------------------------------

const TEXT_FIELDS = [
  "invoice_number",
  "invoice_date",
  "due_date",
  "supplier_name",
  "customer_name",
  "currency",
] as const;
const NUMERIC_FIELDS = ["subtotal", "tax", "total"] as const;
const NAME_FIELDS = new Set(["supplier_name", "customer_name"]);
const LINE_ITEM_NUMERIC_FIELDS = ["quantity", "unit_price", "tax_rate", "amount"] as const;

type DataRecord = Record<string, unknown>;

function displayValue(value: unknown, field: string): string | null {
  if (value === null || value === undefined) return null;
  if ((NUMERIC_FIELDS as readonly string[]).includes(field) || (LINE_ITEM_NUMERIC_FIELDS as readonly string[]).includes(field)) {
    const num = toNumber(value);
    if (num !== null) {
      if (field === "quantity" || field === "unit_price" || field === "tax_rate") {
        return num.toFixed(4);
      }
      return num.toFixed(2);
    }
  }
  if (field === "invoice_date" || field === "due_date") {
    if (typeof value === "string") {
      const iso = validIsoDate(value);
      if (iso) return iso;
      const collapsed = value.split(/\s+/).filter(Boolean).join(" ");
      return collapsed || null;
    }
  }
  if (typeof value === "string") {
    const collapsed = value.split(/\s+/).filter(Boolean).join(" ");
    return collapsed || null;
  }
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return null;
}

function dateValue(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value === "string") {
    return validIsoDate(value) ?? (value.trim() || null);
  }
  return String(value);
}

function withinTolerance(a: number, b: number, expected: number): boolean {
  return Math.abs(a - b) <= Math.max(VALIDATION_ABS_TOL, Math.abs(expected) * VALIDATION_REL_TOL);
}

function withinRecon(a: number, b: number): boolean {
  return (
    Math.abs(a - b) <=
    Math.max(VALIDATION_ABS_TOL, Math.max(Math.abs(a), Math.abs(b)) * VALIDATION_REL_TOL)
  );
}

function fieldResult(field: string, source: unknown, target: unknown): ReconciliationFieldResult {
  if ((NUMERIC_FIELDS as readonly string[]).includes(field)) {
    const left = toNumber(source);
    const right = toNumber(target);
    let status: string;
    let method: string;
    if (left === null && right === null) {
      status = "match";
      method = "both_missing";
    } else if (left === null || right === null) {
      status = "mismatch";
      method = "missing";
    } else if (withinRecon(left, right)) {
      status = "match";
      method = "tolerance";
    } else {
      status = "mismatch";
      method = "tolerance";
    }
    return {
      field,
      source_value: displayValue(source, field),
      target_value: displayValue(target, field),
      status,
      method,
    };
  }
  if (field === "invoice_date" || field === "due_date") {
    const left = dateValue(source);
    const right = dateValue(target);
    let status: string;
    let method: string;
    if (left === null && right === null) {
      status = "match";
      method = "both_missing";
    } else if (left === null || right === null) {
      status = "mismatch";
      method = "missing";
    } else if (left === right) {
      status = "match";
      method = "exact";
    } else {
      status = "mismatch";
      method = "exact";
    }
    return {
      field,
      source_value: left,
      target_value: right,
      status,
      method,
    };
  }
  if (NAME_FIELDS.has(field)) {
    const left = displayValue(source, field);
    const right = displayValue(target, field);
    let status: string;
    let method: string;
    if (left === null && right === null) {
      status = "match";
      method = "both_missing";
    } else if (left === null || right === null) {
      status = "mismatch";
      method = "missing";
    } else if (supplierNamesMatch(left, right, SUPPLIER_MATCH_THRESHOLD)) {
      if (supplierCanonical(left) === supplierCanonical(right)) {
        status = "match";
        method = "normalized";
      } else {
        status = "match";
        method = "fuzzy";
      }
    } else {
      status = "mismatch";
      method = "fuzzy";
    }
    return { field, source_value: left, target_value: right, status, method };
  }
  // invoice_number / currency: normalized exact comparison.
  const left = displayValue(source, field);
  const right = displayValue(target, field);
  const leftKey = field === "currency" && left ? left.toUpperCase() : left;
  const rightKey = field === "currency" && right ? right.toUpperCase() : right;
  let status: string;
  let method: string;
  if (leftKey === null && rightKey === null) {
    status = "match";
    method = "both_missing";
  } else if (leftKey === null || rightKey === null) {
    status = "mismatch";
    method = "missing";
  } else if (normalizeKey(leftKey) === normalizeKey(rightKey)) {
    status = "match";
    method = "normalized";
  } else {
    status = "mismatch";
    method = "normalized";
  }
  return { field, source_value: left, target_value: right, status, method };
}

function lineItemDisplay(item: DataRecord, index: number): Record<string, unknown> {
  const result: Record<string, unknown> = {
    line_no: Number(item.line_no) || index + 1,
    description: displayValue(item.description, "description"),
  };
  for (const field of LINE_ITEM_NUMERIC_FIELDS) {
    result[field] = displayValue(item[field], field);
  }
  return result;
}

function lineItemSimilarity(source: DataRecord, target: DataRecord): [number, number] {
  const sourceKey = supplierCanonical(
    typeof source.description === "string" ? source.description : null,
  );
  const targetKey = supplierCanonical(
    typeof target.description === "string" ? target.description : null,
  );
  let descSimilarity: number;
  if ((!sourceKey && !targetKey) || sourceKey === targetKey) {
    descSimilarity = 1;
  } else {
    descSimilarity = trigramSimilarity(sourceKey, targetKey);
  }
  let numericTotal = 0;
  let numericMatches = 0;
  for (const field of LINE_ITEM_NUMERIC_FIELDS) {
    const left = toNumber(source[field]);
    const right = toNumber(target[field]);
    if (left === null && right === null) continue;
    numericTotal += 1;
    if (left !== null && right !== null && (field === "quantity" ? left === right : withinRecon(left, right))) {
      numericMatches += 1;
    }
  }
  const numericSimilarity = numericTotal ? numericMatches / numericTotal : 1;
  return [descSimilarity, numericSimilarity];
}

export function compareLineItems(
  sourceItems: unknown,
  targetItems: unknown,
): ReconciliationLineItemResults {
  const source = Array.isArray(sourceItems)
    ? sourceItems.filter((item): item is DataRecord => typeof item === "object" && item !== null)
    : [];
  const target = Array.isArray(targetItems)
    ? targetItems.filter((item): item is DataRecord => typeof item === "object" && item !== null)
    : [];
  const usedTarget = new Set<number>();
  const pairs: ReconciliationLineItemPair[] = [];
  const unmatchedSource: Array<Record<string, unknown>> = [];

  source.forEach((sourceItem, sIndex) => {
    let best: { score: number; tIndex: number; descSim: number } | null = null;
    target.forEach((targetItem, tIndex) => {
      if (usedTarget.has(tIndex)) return;
      const [descSim, numSim] = lineItemSimilarity(sourceItem, targetItem);
      const eligible = descSim >= 0.5 || (descSim >= 0.3 && numSim >= 1);
      if (!eligible) return;
      const score = 0.6 * descSim + 0.4 * numSim;
      if (best === null || score > best.score) {
        best = { score, tIndex, descSim };
      }
    });
    if (best === null) {
      unmatchedSource.push(lineItemDisplay(sourceItem, sIndex));
      return;
    }
    const chosen = best as { score: number; tIndex: number; descSim: number };
    usedTarget.add(chosen.tIndex);
    const targetItem = target[chosen.tIndex];
    const differences: Array<{ field: string; source_value: string | null; target_value: string | null }> = [];
    const sourceDescription = displayValue(sourceItem.description, "description");
    const targetDescription = displayValue(targetItem.description, "description");
    if (chosen.descSim < 1 && sourceDescription !== targetDescription) {
      differences.push({
        field: "description",
        source_value: sourceDescription,
        target_value: targetDescription,
      });
    }
    for (const field of LINE_ITEM_NUMERIC_FIELDS) {
      const sNum = toNumber(sourceItem[field]);
      const tNum = toNumber(targetItem[field]);
      let mismatch: boolean;
      if (field === "quantity") {
        mismatch = sNum !== tNum;
      } else {
        mismatch =
          (sNum === null) !== (tNum === null) ||
          (sNum !== null && tNum !== null && !withinRecon(sNum, tNum));
      }
      if (mismatch) {
        differences.push({
          field,
          source_value: displayValue(sourceItem[field], field),
          target_value: displayValue(targetItem[field], field),
        });
      }
    }
    pairs.push({
      source_line_no: Number(sourceItem.line_no) || sIndex + 1,
      target_line_no: Number(targetItem.line_no) || chosen.tIndex + 1,
      status: differences.length ? "mismatch" : "match",
      description_similarity: roundTo(chosen.descSim, 4),
      differences,
    });
  });

  const unmatchedTarget = target
    .map((item, index) => ({ item, index }))
    .filter(({ index }) => !usedTarget.has(index))
    .map(({ item, index }) => lineItemDisplay(item, index));
  const mismatchedPairs = pairs.filter((pair) => pair.status === "mismatch").length;
  const hasGap = Boolean(mismatchedPairs || unmatchedSource.length || unmatchedTarget.length);
  let status: string;
  if (!hasGap) status = "matched";
  else if (
    pairs.length &&
    mismatchedPairs + unmatchedSource.length + unmatchedTarget.length <
      source.length + target.length
  ) {
    status = "partial";
  } else {
    status = "mismatched";
  }
  return {
    status,
    source_count: source.length,
    target_count: target.length,
    matched_count: pairs.filter((pair) => pair.status === "match").length,
    mismatched_count: mismatchedPairs,
    pairs,
    unmatched_source: unmatchedSource,
    unmatched_target: unmatchedTarget,
  };
}

export interface CompareRecordsResult {
  status: string;
  score: number;
  field_results: ReconciliationFieldResult[];
  line_item_results: ReconciliationLineItemResults;
}

export function compareRecords(sourceData: unknown, targetData: unknown): CompareRecordsResult {
  const source: DataRecord =
    typeof sourceData === "object" && sourceData !== null ? (sourceData as DataRecord) : {};
  const target: DataRecord =
    typeof targetData === "object" && targetData !== null ? (targetData as DataRecord) : {};
  const fieldResults = [...TEXT_FIELDS, ...NUMERIC_FIELDS].map((field) =>
    fieldResult(field, source[field], target[field]),
  );
  const lineResults = compareLineItems(source.line_items, target.line_items);
  const matchedUnits =
    fieldResults.filter((result) => result.status === "match").length + lineResults.matched_count;
  const totalUnits =
    fieldResults.length +
    lineResults.matched_count +
    lineResults.mismatched_count +
    (lineResults.unmatched_source?.length ?? 0) +
    (lineResults.unmatched_target?.length ?? 0);
  const hasFieldMismatch = fieldResults.some((result) => result.status === "mismatch");
  const lineMismatch = Boolean(
    lineResults.mismatched_count ||
      (lineResults.unmatched_source?.length ?? 0) ||
      (lineResults.unmatched_target?.length ?? 0),
  );
  let status: string;
  if (!hasFieldMismatch && !lineMismatch) status = "matched";
  else if (matchedUnits > 0) status = "partial";
  else status = "mismatched";
  const score = totalUnits ? roundTo(matchedUnits / totalUnits, 4) : 0;
  return { status, score, field_results: fieldResults, line_item_results: lineResults };
}

// ---------------------------------------------------------------------------
// Mini re-validator (managed subset) + finding sync
// ---------------------------------------------------------------------------

export const AUTO_RESOLVE_NOTE = "Auto-resolved: condition no longer present";
export const AUTO_RESOLVER = "system-auto";

export const RULE_SPECS: Record<string, { severity: string; blocks: boolean }> = {
  MISSING_REQUIRED_FIELD: { severity: "error", blocks: true },
  TOTAL_MISMATCH: { severity: "error", blocks: true },
  SUBTOTAL_MISMATCH: { severity: "error", blocks: true },
  LINE_ITEM_MATH: { severity: "warning", blocks: true },
  CROSS_DOC_MISMATCH: { severity: "error", blocks: true },
};

/** Rule codes the demo store recomputes; everything else in the snapshot is preserved. */
export const MANAGED_RULES = new Set(Object.keys(RULE_SPECS));

export interface FindingDraft {
  rule_code: string;
  severity: string;
  field: string | null;
  message: string;
  expected: string | null;
  actual: string | null;
  blocks_auto_approval: boolean;
  record_index: number;
  detail: Record<string, unknown> | null;
}

export interface FindingDiff {
  created: number;
  kept_open: number;
  reopened: number;
  auto_resolved: number;
  kept_resolved: number;
  kept_ignored: number;
}

export function emptyDiff(): FindingDiff {
  return {
    created: 0,
    kept_open: 0,
    reopened: 0,
    auto_resolved: 0,
    kept_resolved: 0,
    kept_ignored: 0,
  };
}

export function addDiff(target: FindingDiff, addition: FindingDiff): void {
  target.created += addition.created;
  target.kept_open += addition.kept_open;
  target.reopened += addition.reopened;
  target.auto_resolved += addition.auto_resolved;
  target.kept_resolved += addition.kept_resolved;
  target.kept_ignored += addition.kept_ignored;
}

function cut(value: string | null | undefined): string | null {
  if (value === null || value === undefined) return null;
  return value.slice(0, 255);
}

function draft(
  ruleCode: string,
  recordIndex: number,
  field: string | null,
  message: string,
  expected: string | null,
  actual: string | null,
  detail: Record<string, unknown> = {},
): FindingDraft {
  const spec = RULE_SPECS[ruleCode];
  return {
    rule_code: ruleCode,
    severity: spec.severity,
    field,
    message,
    expected: cut(expected),
    actual: cut(actual),
    blocks_auto_approval: spec.blocks,
    record_index: recordIndex,
    detail: Object.keys(detail).length ? detail : null,
  };
}

function fmtMoney(value: number): string {
  return value.toFixed(2);
}

function isMissing(value: unknown): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === "string") return value.trim() === "";
  return false;
}

/**
 * Build validation drafts for the managed rule subset for one record.
 * `reconciliations` are all stored reconciliations (used for CROSS_DOC_MISMATCH
 * on the source document of each non-matching pair).
 */
export function buildDrafts(
  documentId: string,
  recordIndex: number,
  data: Partial<InvoiceData> | Record<string, unknown>,
  reconciliations: ReconciliationOut[],
): FindingDraft[] {
  const drafts: FindingDraft[] = [];
  const record = data as Record<string, unknown>;
  const documentType = typeof record.document_type === "string" ? record.document_type : null;
  const skipFieldRules = documentType === "other";

  if (!skipFieldRules) {
    // MISSING_REQUIRED_FIELD
    for (const field of ["invoice_number", "invoice_date", "supplier_name", "total"]) {
      if (isMissing(record[field])) {
        drafts.push(
          draft(
            "MISSING_REQUIRED_FIELD",
            recordIndex,
            field,
            `Required field '${field}' is missing`,
            "present",
            "missing",
          ),
        );
      }
    }

    // TOTAL_MISMATCH
    const subtotal = toNumber(record.subtotal);
    const tax = toNumber(record.tax);
    const total = toNumber(record.total);
    if (subtotal !== null && total !== null) {
      const expected = subtotal + (tax ?? 0);
      const taxInclusive = tax !== null && withinTolerance(total, subtotal, subtotal);
      if (!withinTolerance(total, expected, expected) && !taxInclusive) {
        drafts.push(
          draft(
            "TOTAL_MISMATCH",
            recordIndex,
            "total",
            `total (${fmtMoney(total)}) does not equal subtotal + tax (${fmtMoney(expected)})`,
            fmtMoney(expected),
            fmtMoney(total),
            { subtotal: fmtMoney(subtotal), tax: tax === null ? null : fmtMoney(tax), total: fmtMoney(total) },
          ),
        );
      }
    }

    // SUBTOTAL_MISMATCH
    const items = Array.isArray(record.line_items) ? record.line_items : [];
    if (items.length && subtotal !== null) {
      const amounts: number[] = [];
      for (const item of items) {
        if (typeof item !== "object" || item === null) continue;
        const amount = toNumber((item as Record<string, unknown>).amount);
        if (amount !== null) amounts.push(amount);
      }
      if (amounts.length) {
        const sum = amounts.reduce((acc, value) => acc + value, 0);
        if (!withinTolerance(sum, subtotal, sum)) {
          drafts.push(
            draft(
              "SUBTOTAL_MISMATCH",
              recordIndex,
              "subtotal",
              `Sum of line items (${fmtMoney(sum)}) does not equal subtotal (${fmtMoney(subtotal)})`,
              fmtMoney(sum),
              fmtMoney(subtotal),
              { line_item_count: amounts.length },
            ),
          );
        }
      }
    }

    // LINE_ITEM_MATH
    items.forEach((item, index) => {
      if (typeof item !== "object" || item === null) return;
      const row = item as Record<string, unknown>;
      const quantity = toNumber(row.quantity);
      const unitPrice = toNumber(row.unit_price);
      const amount = toNumber(row.amount);
      if (quantity === null || unitPrice === null || amount === null) return;
      const expected = quantity * unitPrice;
      if (!withinTolerance(amount, expected, expected)) {
        drafts.push(
          draft(
            "LINE_ITEM_MATH",
            recordIndex,
            `line_items.${index}.amount`,
            `Line item ${index + 1}: ${quantity} x ${unitPrice} = ${fmtMoney(expected)}, but amount is ${fmtMoney(amount)}`,
            fmtMoney(expected),
            fmtMoney(amount),
            { index, quantity: String(quantity), unit_price: String(unitPrice), amount: String(amount) },
          ),
        );
      }
    });
  }

  // CROSS_DOC_MISMATCH from reconciliations where this document is the source.
  for (const reconciliation of reconciliations) {
    if (
      reconciliation.source_document_id !== documentId ||
      (reconciliation.source_record_index ?? 0) !== recordIndex ||
      reconciliation.status === "matched"
    ) {
      continue;
    }
    const detailBase = {
      reconciliation_id: reconciliation.id,
      source_document_id: reconciliation.source_document_id,
      target_document_id: reconciliation.target_document_id,
    };
    const pushMismatch = (
      field: string,
      sourceValue: string | null,
      targetValue: string | null,
    ) => {
      const fieldName = field.slice(0, 64);
      drafts.push(
        draft(
          "CROSS_DOC_MISMATCH",
          recordIndex,
          fieldName,
          `Reconciliation mismatch on '${fieldName}': ${sourceValue ?? ""} vs ${targetValue ?? ""}`,
          sourceValue ?? "",
          targetValue ?? "",
          { ...detailBase, field: fieldName },
        ),
      );
    };
    for (const item of reconciliation.field_results ?? []) {
      if (item.status !== "mismatch") continue;
      pushMismatch(item.field || "unknown", item.source_value, item.target_value);
    }
    const lineResults = reconciliation.line_item_results ?? {};
    for (const pair of lineResults.pairs ?? []) {
      if (pair.status !== "mismatch" || !Array.isArray(pair.differences)) continue;
      for (const difference of pair.differences) {
        pushMismatch(
          `line_items.${pair.source_line_no}.${difference.field || "line_item"}`,
          difference.source_value,
          difference.target_value,
        );
      }
    }
    if (Array.isArray(lineResults.unmatched_source) && lineResults.unmatched_source.length) {
      pushMismatch(
        "line_items.unmatched_source",
        String(lineResults.unmatched_source.length),
        "0",
      );
    }
    if (Array.isArray(lineResults.unmatched_target) && lineResults.unmatched_target.length) {
      pushMismatch(
        "line_items.unmatched_target",
        "0",
        String(lineResults.unmatched_target.length),
      );
    }
  }

  return drafts;
}

function findingKey(row: {
  rule_code: string;
  field: string | null;
  expected: string | null;
  actual: string | null;
}): string {
  return [
    row.rule_code,
    row.field ?? "",
    cut(row.expected) ?? "",
    cut(row.actual) ?? "",
  ].join("\u0000");
}

function isManaged(ruleCode: string): boolean {
  return MANAGED_RULES.has(ruleCode);
}

/**
 * Sync drafts into the full findings list for one record (backend keep-resolved
 * semantics). Only managed rule codes are touched; other rows pass through.
 * Pure with respect to `existing` (returns a new combined array; rows mutated
 * are clones so callers can clone upfront when needed).
 */
export function syncRecordFindings(
  existing: Finding[],
  recordIndex: number,
  drafts: FindingDraft[],
  nextId: () => number,
  nowIso: string,
  extractionVersion: number | null,
): { findings: Finding[]; diff: FindingDiff } {
  const diff = emptyDiff();
  const existingClones = existing.map((row) => ({ ...row }));
  const recordRows = existingClones.filter((row) => row.record_index === recordIndex);
  const otherRows = existingClones.filter((row) => row.record_index !== recordIndex);

  const byKey = new Map<string, Finding[]>();
  for (const row of recordRows) {
    const key = findingKey(row);
    const bucket = byKey.get(key);
    if (bucket) bucket.push(row);
    else byKey.set(key, [row]);
  }

  const desired = new Map<string, FindingDraft>();
  for (const item of drafts) {
    if (!isManaged(item.rule_code)) continue;
    const key = findingKey(item);
    if (!desired.has(key)) desired.set(key, item);
  }

  const newRows: Finding[] = [];
  for (const [key, item] of desired) {
    const rows = byKey.get(key) ?? [];
    const openRow = rows.find((row) => row.status === "open");
    if (openRow) {
      openRow.message = item.message;
      openRow.severity = item.severity;
      openRow.blocks_auto_approval = item.blocks_auto_approval;
      openRow.detail = item.detail;
      openRow.extraction_version = extractionVersion;
      openRow.updated_at = nowIso;
      diff.kept_open += 1;
      continue;
    }
    if (rows.some((row) => row.status === "ignored")) {
      diff.kept_ignored += 1;
      continue;
    }
    const resolvedRows = rows.filter((row) => row.status === "resolved");
    if (resolvedRows.some((row) => (row.resolution_note ?? "") !== AUTO_RESOLVE_NOTE)) {
      // Manually resolved by a user: keep the history, do not reopen.
      diff.kept_resolved += 1;
      continue;
    }
    if (resolvedRows.length) {
      const latest = resolvedRows.reduce((a, b) => (a.id >= b.id ? a : b));
      latest.status = "open";
      latest.message = item.message;
      latest.severity = item.severity;
      latest.blocks_auto_approval = item.blocks_auto_approval;
      latest.detail = item.detail;
      latest.extraction_version = extractionVersion;
      latest.resolved_at = null;
      latest.resolved_by = null;
      latest.resolution_note = null;
      latest.updated_at = nowIso;
      diff.reopened += 1;
      continue;
    }
    const created: Finding = {
      id: nextId(),
      rule_code: item.rule_code,
      severity: item.severity,
      field: item.field,
      message: item.message,
      expected: item.expected,
      actual: item.actual,
      status: "open",
      record_index: recordIndex,
      blocks_auto_approval: item.blocks_auto_approval,
      resolution_note: null,
      resolved_by: null,
      resolved_at: null,
      extraction_version: extractionVersion,
      detail: item.detail,
      created_at: nowIso,
      updated_at: nowIso,
    };
    newRows.push(created);
    diff.created += 1;
  }

  for (const row of recordRows) {
    if (!isManaged(row.rule_code)) continue;
    if (desired.has(findingKey(row))) continue;
    if (row.status === "open") {
      row.status = "resolved";
      row.resolution_note = AUTO_RESOLVE_NOTE;
      row.resolved_by = AUTO_RESOLVER;
      row.resolved_at = nowIso;
      row.updated_at = nowIso;
      diff.auto_resolved += 1;
    }
  }

  const combined = [...otherRows, ...recordRows, ...newRows].sort((a, b) => a.id - b.id);
  return { findings: combined, diff };
}

/** True when the finding blocks approval (and is open). */
export function isBlockingFinding(finding: Finding): boolean {
  if (finding.status !== "open") return false;
  if (typeof finding.blocks_auto_approval === "boolean") return finding.blocks_auto_approval;
  return finding.severity === "error";
}

/**
 * Find the reconciliation match score between two records (port of
 * `_record_matches`) so the demo auto-matcher picks the same pairs.
 */
export function reconciliationMatchScore(
  source: Partial<InvoiceData>,
  target: Partial<InvoiceData>,
): { ok: boolean; score: number } {
  const sourceNumber = normalizeKey(source.invoice_number);
  const targetNumber = normalizeKey(target.invoice_number);
  const numberMatch = Boolean(sourceNumber && targetNumber && sourceNumber === targetNumber);
  const supplierMatch = supplierNamesMatch(source.supplier_name, target.supplier_name, SUPPLIER_MATCH_THRESHOLD);
  const sourceTotal = toNumber(source.total);
  const targetTotal = toNumber(target.total);
  const totalMatch =
    sourceTotal !== null && targetTotal !== null && withinRecon(sourceTotal, targetTotal);
  if (!(numberMatch || (supplierMatch && totalMatch))) return { ok: false, score: 0 };
  let score = 0;
  if (numberMatch) score += 2;
  if (supplierMatch) score += 1;
  if (totalMatch) score += 1;
  if (source.invoice_date && target.invoice_date && source.invoice_date === target.invoice_date) {
    score += 0.5;
  }
  return { ok: true, score };
}

export function isSpreadsheetDoc(doc: { extension: string; doc_type: string | null }): boolean {
  const ext = (doc.extension || "").toLowerCase().replace(/^\./, "");
  return ext === "csv" || ext === "xls" || ext === "xlsx" || doc.doc_type === "spreadsheet_invoice";
}

export interface LineItemPatch {
  line_no?: number;
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  tax_rate: number | null;
  amount: number | null;
}

export function normalizePatchLineItems(items: unknown): LineItemPatch[] {
  if (!Array.isArray(items)) {
    throw new ValidationError("line_items", "must be a list of line items");
  }
  if (items.length > 500) {
    throw new ValidationError("line_items", "at most 500 line items");
  }
  const normalized: LineItemPatch[] = [];
  items.forEach((raw, index) => {
    if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
      throw new ValidationError(`line_items.${index}`, "must be an object");
    }
    const row = raw as Record<string, unknown>;
    const description = optionalText(row.description, `line_items.${index}.description`, 1000);
    const numbers: Record<string, number | null> = {};
    for (const [name, decimals] of [
      ["quantity", 4],
      ["unit_price", 4],
      ["tax_rate", 4],
      ["amount", 2],
    ] as const) {
      const value = row[name];
      if (value === null || value === undefined || value === "") {
        numbers[name] = null;
        continue;
      }
      if (typeof value === "boolean" || (typeof value !== "number" && typeof value !== "string")) {
        throw new ValidationError(`line_items.${index}.${name}`, "must be a number or null");
      }
      const parsed = toNumber(value);
      if (parsed === null) {
        throw new ValidationError(`line_items.${index}.${name}`, "must be a number or null");
      }
      numbers[name] = roundTo(parsed, decimals);
    }
    if (
      description === null &&
      Object.values(numbers).every((value) => value === null)
    ) {
      return;
    }
    normalized.push({
      line_no: normalized.length + 1,
      description,
      quantity: numbers.quantity,
      unit_price: numbers.unit_price,
      tax_rate: numbers.tax_rate,
      amount: numbers.amount,
    });
  });
  return normalized;
}

export class ValidationError extends Error {
  field: string;
  constructor(field: string, message: string) {
    super(`Invalid value for '${field}': ${message}`);
    this.name = "ValidationError";
    this.field = field;
  }
}

function optionalText(value: unknown, field: string, limit: number): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value !== "string") throw new ValidationError(field, "must be a string or null");
  const cleaned = value.replace(/\u00a0/g, " ").split(/\s+/).filter(Boolean).join(" ");
  if (!cleaned) return null;
  if (cleaned.length > limit) {
    throw new ValidationError(field, `must be at most ${limit} characters`);
  }
  return cleaned;
}

export { optionalText as normalizeOptionalText, validIsoDate as normalizeIsoDate };
