/**
 * Pure helpers for the Document detail page (Plan 5).
 *
 * Kept free of React/DOM so the draft/patch/validation rules that guard
 * `PATCH /documents/{id}/extraction` can be unit-tested directly against the
 * backend contract (apps/api/ledgerlens/api/routes/extraction.py).
 */

import type {
  DocumentDetail,
  EvidenceEntry,
  Extraction,
  Finding,
  InvoiceData,
  LineItem,
  LineItemInput,
  RecordOut,
} from "../../types";
import { fieldLabel } from "../../lib/domain";

// ---------------------------------------------------------------------------
// Editable schema (mirrors backend MANUAL_SCALAR_FIELDS)
// ---------------------------------------------------------------------------

export const SCALAR_FIELDS = [
  "document_type",
  "invoice_number",
  "invoice_date",
  "due_date",
  "supplier_name",
  "supplier_address",
  "supplier_tax_id",
  "customer_name",
  "customer_address",
  "currency",
  "subtotal",
  "tax",
  "total",
] as const;

export type ScalarField = (typeof SCALAR_FIELDS)[number];

/** Order used by the extraction form grid. */
export const FORM_FIELD_ORDER: readonly ScalarField[] = [
  "document_type",
  "supplier_name",
  "invoice_number",
  "invoice_date",
  "due_date",
  "currency",
  "subtotal",
  "tax",
  "total",
  "customer_name",
  "supplier_tax_id",
  "supplier_address",
  "customer_address",
];

export const DOCUMENT_TYPE_OPTIONS = [
  "invoice",
  "receipt",
  "spreadsheet_invoice",
  "other",
  "unknown",
] as const;

export const NUMERIC_SCALAR_FIELDS: readonly ScalarField[] = [
  "subtotal",
  "tax",
  "total",
];

export const DATE_SCALAR_FIELDS: readonly ScalarField[] = [
  "invoice_date",
  "due_date",
];

export const TEXTAREA_FIELDS: readonly ScalarField[] = [
  "supplier_address",
  "customer_address",
];

/** Backend text limits (_clean_text). */
export const SCALAR_MAX_LENGTH: Partial<Record<ScalarField, number>> = {
  invoice_number: 128,
  supplier_name: 255,
  customer_name: 255,
  supplier_address: 500,
  customer_address: 500,
  supplier_tax_id: 64,
};

export const LINE_ITEM_SUBFIELDS = [
  "description",
  "quantity",
  "unit_price",
  "tax_rate",
  "amount",
] as const;

export type LineItemSubfield = (typeof LINE_ITEM_SUBFIELDS)[number];

/** Subfields shown in the line-item editor (tax_rate is preserved, not edited). */
export const LINE_ITEM_EDITABLE_FIELDS = [
  "description",
  "quantity",
  "unit_price",
  "amount",
] as const;

export type LineItemEditableField = (typeof LINE_ITEM_EDITABLE_FIELDS)[number];

export const LINE_ITEM_MATH_TOLERANCE = 0.02;

const NUMERIC_EPSILON = 1e-6;

// ---------------------------------------------------------------------------
// Draft state
// ---------------------------------------------------------------------------

export interface DraftLineItem {
  /** Stable local React key (never sent to the API). */
  key: string;
  description: string;
  quantity: string;
  unit_price: string;
  amount: string;
  tax_rate: string;
  /** True when the source line item carried a `tax_rate` key. */
  hasTaxRate: boolean;
}

export interface DraftState {
  fields: Record<ScalarField, string>;
  lineItems: DraftLineItem[];
}

/** Validation messages keyed by canonical field key (e.g. `total`, `line_items.0.amount`). */
export type FieldErrors = Record<string, string>;

let draftRowSeq = 0;

export function nextDraftRowKey(): string {
  draftRowSeq += 1;
  return `row-${draftRowSeq}`;
}

export function createDraftLineItem(): DraftLineItem {
  return {
    key: nextDraftRowKey(),
    description: "",
    quantity: "",
    unit_price: "",
    amount: "",
    tax_rate: "",
    hasTaxRate: false,
  };
}

/** DOM id for a form control keyed by canonical field key (also used by error-summary links). */
export function fieldElementId(key: string): string {
  return `detail-field-${key.replace(/[^a-zA-Z0-9]+/g, "-")}`;
}

// ---------------------------------------------------------------------------
// Scalar parsing / formatting
// ---------------------------------------------------------------------------

/** Collapse whitespace the same way the backend `_clean_text` does. */
export function normalizeText(value: string): string {
  return value
    .replace(/\u00a0/g, " ")
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");
}

export function numberToInput(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "";
  if (Object.is(value, -0)) return "0";
  return String(value);
}

/** Parse a nullable decimal input ("1,210.00" -> 1210). Empty/invalid -> null. */
export function parseNumberText(text: string): number | null {
  const trimmed = text.trim().replace(/,/g, "");
  if (!trimmed) return null;
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(trimmed)) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
}

/** Empty is valid (nullable field); anything non-empty must parse as a number. */
export function isValidNumberText(text: string): boolean {
  const trimmed = text.trim();
  if (!trimmed) return true;
  return parseNumberText(trimmed) !== null;
}

const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

/** Strict calendar check for `YYYY-MM-DD` (rejects 2026-02-30). */
export function isValidIsoDate(text: string): boolean {
  const match = ISO_DATE_RE.exec(text.trim());
  if (!match) return false;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (month < 1 || month > 12 || day < 1 || day > 31) return false;
  const date = new Date(Date.UTC(year, month - 1, day));
  return (
    date.getUTCFullYear() === year &&
    date.getUTCMonth() === month - 1 &&
    date.getUTCDate() === day
  );
}

function parseOriginalNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") return parseNumberText(value);
  return null;
}

// ---------------------------------------------------------------------------
// Draft <-> extraction data
// ---------------------------------------------------------------------------

function rawScalar(data: InvoiceData, field: ScalarField): unknown {
  return (data as unknown as Record<string, unknown>)[field];
}

export function parseDraft(data: InvoiceData): DraftState {
  const fields = {} as Record<ScalarField, string>;
  for (const field of SCALAR_FIELDS) {
    const raw = rawScalar(data, field);
    if (field === "subtotal" || field === "tax" || field === "total") {
      fields[field] = numberToInput(parseOriginalNumber(raw));
    } else if (field === "currency") {
      fields[field] = raw === null || raw === undefined ? "" : String(raw).trim().toUpperCase();
    } else {
      fields[field] = raw === null || raw === undefined ? "" : String(raw);
    }
  }

  const sourceItems: LineItem[] = Array.isArray(data.line_items) ? data.line_items : [];
  const lineItems: DraftLineItem[] = sourceItems.map((item, index) => ({
    key: `orig-${index}`,
    description: item?.description ?? "",
    quantity: numberToInput(parseOriginalNumber(item?.quantity)),
    unit_price: numberToInput(parseOriginalNumber(item?.unit_price)),
    amount: numberToInput(parseOriginalNumber(item?.amount)),
    tax_rate: numberToInput(parseOriginalNumber(item?.tax_rate)),
    hasTaxRate: item !== null && item !== undefined && Object.prototype.hasOwnProperty.call(item, "tax_rate"),
  }));

  return { fields, lineItems };
}

export function draftsEqual(a: DraftState, b: DraftState): boolean {
  for (const field of SCALAR_FIELDS) {
    if ((a.fields[field] ?? "") !== (b.fields[field] ?? "")) return false;
  }
  if (a.lineItems.length !== b.lineItems.length) return false;
  for (let index = 0; index < a.lineItems.length; index += 1) {
    const left = a.lineItems[index];
    const right = b.lineItems[index];
    if (
      left.key !== right.key ||
      left.description !== right.description ||
      left.quantity !== right.quantity ||
      left.unit_price !== right.unit_price ||
      left.amount !== right.amount ||
      left.tax_rate !== right.tax_rate ||
      left.hasTaxRate !== right.hasTaxRate
    ) {
      return false;
    }
  }
  return true;
}

// ---------------------------------------------------------------------------
// Validation
// ---------------------------------------------------------------------------

export function validateDraft(draft: DraftState): FieldErrors {
  const errors: FieldErrors = {};

  for (const field of SCALAR_FIELDS) {
    const value = draft.fields[field] ?? "";
    const trimmed = value.trim();

    if (field === "invoice_date" || field === "due_date") {
      if (trimmed && !isValidIsoDate(trimmed)) {
        errors[field] = `Enter ${fieldLabel(field).toLowerCase()} as YYYY-MM-DD, like 2026-03-27`;
      }
    } else if (field === "currency") {
      if (trimmed && !/^[A-Za-z]{3}$/.test(trimmed)) {
        errors[field] = "Enter a 3-letter currency code, like USD";
      }
    } else if (field === "subtotal" || field === "tax" || field === "total") {
      if (trimmed && !isValidNumberText(trimmed)) {
        errors[field] = `Enter ${fieldLabel(field)} as a number, like 1210.00`;
      }
    } else if (field === "document_type") {
      if (trimmed && !(DOCUMENT_TYPE_OPTIONS as readonly string[]).includes(trimmed)) {
        errors[field] = "Choose a document type from the list";
      }
    } else {
      const max = SCALAR_MAX_LENGTH[field];
      if (max !== undefined && normalizeText(value).length > max) {
        errors[field] = `${fieldLabel(field)} must be ${max} characters or fewer`;
      }
    }
  }

  draft.lineItems.forEach((row, index) => {
    const lineNo = index + 1;
    const numericFields: ReadonlyArray<readonly [LineItemEditableField | "tax_rate", string]> = [
      ["quantity", "Qty"],
      ["unit_price", "Unit price"],
      ["amount", "Line total"],
      ["tax_rate", "Tax rate"],
    ];
    for (const [sub, label] of numericFields) {
      const text = row[sub] ?? "";
      if (text.trim() && !isValidNumberText(text)) {
        errors[`line_items.${index}.${sub}`] = `Enter ${label} on line ${lineNo} as a number`;
      }
    }
    if (normalizeText(row.description).length > 1000) {
      errors[`line_items.${index}.description`] = `Description on line ${lineNo} must be 1000 characters or fewer`;
    }
  });

  return errors;
}

// ---------------------------------------------------------------------------
// Line item math hint
// ---------------------------------------------------------------------------

export interface LineItemNumbers {
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
}

export interface LineItemMathMismatch {
  product: number;
  amount: number;
}

export function lineItemMathMismatch(item: LineItemNumbers): LineItemMathMismatch | null {
  const { quantity, unit_price, amount } = item;
  if (quantity === null || unit_price === null || amount === null) return null;
  if (!Number.isFinite(quantity) || !Number.isFinite(unit_price) || !Number.isFinite(amount)) {
    return null;
  }
  const product = quantity * unit_price;
  if (Math.abs(product - amount) > LINE_ITEM_MATH_TOLERANCE + 1e-9) {
    return { product, amount };
  }
  return null;
}

export function draftLineItemNumbers(row: DraftLineItem): LineItemNumbers {
  return {
    quantity: parseNumberText(row.quantity),
    unit_price: parseNumberText(row.unit_price),
    amount: parseNumberText(row.amount),
  };
}

// ---------------------------------------------------------------------------
// Line item change detection + patch building
// ---------------------------------------------------------------------------

interface NormalizedLineRow {
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
  tax_rate: number | null;
}

function normalizeDescription(value: string | null | undefined): string | null {
  if (value === null || value === undefined) return null;
  const cleaned = normalizeText(String(value));
  return cleaned ? cleaned : null;
}

function draftRowToNormalized(row: DraftLineItem): NormalizedLineRow {
  const hasTaxRateValue = row.hasTaxRate || row.tax_rate.trim() !== "";
  return {
    description: normalizeDescription(row.description),
    quantity: parseNumberText(row.quantity),
    unit_price: parseNumberText(row.unit_price),
    amount: parseNumberText(row.amount),
    tax_rate: hasTaxRateValue ? parseNumberText(row.tax_rate) : null,
  };
}

function originalRowToNormalized(item: LineItem): NormalizedLineRow {
  return {
    description: normalizeDescription(item.description),
    quantity: parseOriginalNumber(item.quantity),
    unit_price: parseOriginalNumber(item.unit_price),
    amount: parseOriginalNumber(item.amount),
    tax_rate: parseOriginalNumber(item.tax_rate),
  };
}

function isEmptyNormalizedRow(row: NormalizedLineRow): boolean {
  return (
    row.description === null &&
    row.quantity === null &&
    row.unit_price === null &&
    row.amount === null &&
    row.tax_rate === null
  );
}

function numbersEqual(a: number | null, b: number | null): boolean {
  if (a === null || b === null) return a === b;
  return Math.abs(a - b) <= NUMERIC_EPSILON;
}

function normalizedRowsEqual(a: NormalizedLineRow, b: NormalizedLineRow): boolean {
  return (
    a.description === b.description &&
    numbersEqual(a.quantity, b.quantity) &&
    numbersEqual(a.unit_price, b.unit_price) &&
    numbersEqual(a.amount, b.amount) &&
    numbersEqual(a.tax_rate, b.tax_rate)
  );
}

/**
 * True when the draft's non-empty line items differ from the original
 * extraction's line items. Blank draft rows are ignored (dropped on save,
 * matching the backend).
 */
export function lineItemsDirty(original: LineItem[], draft: DraftLineItem[]): boolean {
  const before = (original ?? [])
    .map(originalRowToNormalized)
    .filter((row) => !isEmptyNormalizedRow(row));
  const after = (draft ?? [])
    .map(draftRowToNormalized)
    .filter((row) => !isEmptyNormalizedRow(row));
  if (before.length !== after.length) return true;
  for (let index = 0; index < before.length; index += 1) {
    if (!normalizedRowsEqual(before[index], after[index])) return true;
  }
  return false;
}

function normalizeScalarDraft(field: ScalarField, text: string): string | number | null {
  const trimmed = text.trim();
  if (field === "subtotal" || field === "tax" || field === "total") {
    return parseNumberText(text);
  }
  if (field === "currency") {
    return trimmed ? trimmed.toUpperCase() : null;
  }
  if (field === "document_type" || field === "invoice_date" || field === "due_date") {
    return trimmed || null;
  }
  const cleaned = normalizeText(text);
  return cleaned || null;
}

function scalarEqual(field: ScalarField, originalValue: unknown, draftValue: string | number | null): boolean {
  if (field === "subtotal" || field === "tax" || field === "total") {
    return numbersEqual(parseOriginalNumber(originalValue), draftValue as number | null);
  }
  if (field === "currency") {
    const original =
      originalValue === null || originalValue === undefined
        ? null
        : String(originalValue).trim().toUpperCase() || null;
    return original === draftValue;
  }
  const original =
    originalValue === null || originalValue === undefined
      ? null
      : normalizeText(String(originalValue)) || null;
  return original === draftValue;
}

export interface DraftExtractionPatch {
  fields?: Record<string, unknown>;
  line_items?: LineItemInput[];
  changed: boolean;
}

/**
 * Build the `fields` / `line_items` payload for `PATCH .../extraction`.
 * Only changed scalar fields are included; `line_items` is omitted unless the
 * normalized list changed. `tax_rate` is echoed back when the source row had it.
 */
export function buildExtractionPatch(
  original: InvoiceData,
  draft: DraftState,
  originalLineItems: LineItem[] = Array.isArray(original.line_items) ? original.line_items : [],
): DraftExtractionPatch {
  const fields: Record<string, unknown> = {};
  for (const field of SCALAR_FIELDS) {
    const normalized = normalizeScalarDraft(field, draft.fields[field] ?? "");
    if (!scalarEqual(field, rawScalar(original, field), normalized)) {
      fields[field] = normalized;
    }
  }
  const fieldsChanged = Object.keys(fields).length > 0;

  const itemsChanged = lineItemsDirty(originalLineItems, draft.lineItems);
  let lineItems: LineItemInput[] | undefined;
  if (itemsChanged) {
    lineItems = [];
    for (const row of draft.lineItems) {
      const normalized = draftRowToNormalized(row);
      if (isEmptyNormalizedRow(normalized)) continue;
      const item: Record<string, unknown> = {
        description: normalized.description,
        quantity: normalized.quantity,
        unit_price: normalized.unit_price,
        amount: normalized.amount,
      };
      if (row.hasTaxRate || row.tax_rate.trim() !== "") {
        item.tax_rate = normalized.tax_rate;
      }
      lineItems.push(item as LineItemInput);
    }
  }

  const patch: DraftExtractionPatch = { changed: fieldsChanged || itemsChanged };
  if (fieldsChanged) patch.fields = fields;
  if (itemsChanged) patch.line_items = lineItems;
  return patch;
}

// ---------------------------------------------------------------------------
// Evidence helpers
// ---------------------------------------------------------------------------

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Safe lookup of a field's evidence entries (tolerates missing/malformed maps). */
export function evidenceForField(
  evidence: Record<string, EvidenceEntry[]> | null | undefined,
  fieldKey: string | null | undefined,
): EvidenceEntry[] {
  if (!evidence || !fieldKey || !isRecord(evidence)) return [];
  const raw = (evidence as Record<string, unknown>)[fieldKey];
  if (!Array.isArray(raw)) return [];
  return raw.filter((entry): entry is EvidenceEntry => isRecord(entry));
}

export function evidencePage(entry: EvidenceEntry | null | undefined): number | null {
  if (!entry) return null;
  const page = (entry as unknown as Record<string, unknown>).page;
  if (typeof page === "number" && Number.isFinite(page) && page >= 1) return Math.trunc(page);
  return null;
}

/** Normalized `[x0, y0, x1, y1]` in 0..1, or null when absent/invalid. */
export function evidenceBbox(
  entry: EvidenceEntry | null | undefined,
): [number, number, number, number] | null {
  if (!entry) return null;
  const bbox = (entry as unknown as Record<string, unknown>).bbox;
  if (!Array.isArray(bbox) || bbox.length !== 4) return null;
  if (!bbox.every((value): value is number => typeof value === "number" && Number.isFinite(value))) {
    return null;
  }
  const clamp = (value: number) => Math.min(1, Math.max(0, value));
  const x0 = Math.min(clamp(bbox[0]), clamp(bbox[2]));
  const x1 = Math.max(clamp(bbox[0]), clamp(bbox[2]));
  const y0 = Math.min(clamp(bbox[1]), clamp(bbox[3]));
  const y1 = Math.max(clamp(bbox[1]), clamp(bbox[3]));
  if (x1 - x0 <= 0 || y1 - y0 <= 0) return null;
  return [x0, y0, x1, y1];
}

/** Page of the first evidence entry that carries a page (manual entries have none). */
export function firstEvidencePage(entries: EvidenceEntry[] | null | undefined): number | null {
  if (!entries || entries.length === 0) return null;
  for (const entry of entries) {
    const page = evidencePage(entry);
    if (page !== null) return page;
  }
  return null;
}

/** Evidence entries that can be drawn on the given page. */
export function evidenceBoxesForPage(
  evidence: Record<string, EvidenceEntry[]> | null | undefined,
  fieldKey: string | null | undefined,
  pageNo: number,
): Array<{ bbox: [number, number, number, number]; entry: EvidenceEntry }> {
  const boxes: Array<{ bbox: [number, number, number, number]; entry: EvidenceEntry }> = [];
  for (const entry of evidenceForField(evidence, fieldKey)) {
    if (evidencePage(entry) !== pageNo) continue;
    const bbox = evidenceBbox(entry);
    if (!bbox) continue;
    boxes.push({ bbox, entry });
  }
  return boxes;
}

// ---------------------------------------------------------------------------
// Records / findings / history / export helpers
// ---------------------------------------------------------------------------

export function clampRecordIndex(value: unknown, recordCount: number): number {
  const count = Number.isFinite(recordCount) ? Math.max(0, Math.trunc(recordCount)) : 0;
  if (count === 0) return 0;
  let parsed = 0;
  if (typeof value === "number") parsed = value;
  else if (typeof value === "string" && value.trim() !== "") parsed = Number(value);
  if (!Number.isFinite(parsed)) parsed = 0;
  return Math.min(Math.max(Math.trunc(parsed), 0), count - 1);
}

export function recordOptionLabel(record: RecordOut | null | undefined, index: number): string {
  const data = record?.extraction?.data;
  const identity = (data?.supplier_name ?? "").trim() || (data?.invoice_number ?? "").trim();
  return `Record ${index + 1} — ${identity || "no extraction"}`;
}

const SEVERITY_ORDER: Readonly<Record<string, number>> = {
  error: 0,
  warning: 1,
  info: 2,
};

/** Findings sorted by severity (error, warning, info) then id. */
export function sortFindings(findings: Finding[] | null | undefined): Finding[] {
  return [...(findings ?? [])].sort((a, b) => {
    const left = SEVERITY_ORDER[(a.severity ?? "").toLowerCase()] ?? 3;
    const right = SEVERITY_ORDER[(b.severity ?? "").toLowerCase()] ?? 3;
    if (left !== right) return left - right;
    return (a.id ?? 0) - (b.id ?? 0);
  });
}

export function findingStatusLabel(status: string | null | undefined): string {
  switch ((status ?? "").toLowerCase()) {
    case "open":
      return "Open";
    case "resolved":
      return "Resolved";
    case "ignored":
      return "Ignored";
    default: {
      const text = (status ?? "").trim();
      if (!text) return "Open";
      return text.charAt(0).toUpperCase() + text.slice(1);
    }
  }
}

/** `document.uploaded` -> `Document uploaded`; `finding.resolved` -> `Finding resolved`. */
export function humanizeEventType(type: string | null | undefined): string {
  if (!type) return "Event";
  const words = String(type)
    .replace(/[._-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
  if (!words) return "Event";
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function exportFilename(
  supplierName: string | null | undefined,
  filename: string | null | undefined,
): string {
  const base = (supplierName?.trim() || filename?.trim() || "document")
    .replace(/[^a-z0-9-_]+/gi, "-")
    .replace(/^-+|-+$/g, "")
    .toLowerCase();
  return `${base || "document"}.json`;
}

/**
 * Download payload: document summary without the big extraction/findings/records
 * arrays, plus the selected record's extraction and findings.
 */
export function buildExportPayload(
  doc: DocumentDetail,
  extraction: Extraction | null,
  findings: Finding[],
  recordIndex: number,
): Record<string, unknown> {
  const { extraction: _extraction, findings: _findings, records: _records, ...summary } = doc;
  void _extraction;
  void _findings;
  void _records;
  return {
    document: summary,
    record_index: recordIndex,
    extraction: extraction ?? null,
    findings,
  };
}

/** Extraction for a record index from a fresh DocumentDetail response. */
export function extractionForRecord(
  doc: DocumentDetail | null | undefined,
  recordIndex: number,
): Extraction | null {
  if (!doc) return null;
  const records = Array.isArray(doc.records) ? doc.records : [];
  const byIndex = records.find((record) => record.record_index === recordIndex) ?? records[recordIndex];
  return byIndex?.extraction ?? doc.extraction ?? null;
}
