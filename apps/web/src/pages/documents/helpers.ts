/**
 * Pure helpers for the Documents list page (Plan 5):
 * - URL <-> filter/sort/pagination state (deep links from the Dashboard work)
 * - API params + export body builders
 * - active filter count + chips
 * - sort toggling and range labels
 * Re-exports the virtual-window helper so callers/tests have one entry point.
 */
import type {
  DocumentListParams,
  DocumentSort,
  DocumentSummary,
  ExportFormat,
  ExportIn,
} from "../../types";
import {
  RULE_LABELS,
  docTypeLabel,
  documentStatusLabel,
  reviewStatusLabel,
  ruleLabel,
} from "../../lib/domain";
import { fmtDate, fmtNumber } from "../../lib/format";

export { computeVirtualWindow } from "./virtual";
export type { VirtualWindow, VirtualWindowInput } from "./virtual";
export { DEFAULT_OVERSCAN, VIRTUALIZE_AFTER, VIRTUAL_ROW_HEIGHT } from "./virtual";

// ---------------------------------------------------------------------------
// Options & constants
// ---------------------------------------------------------------------------

export type SortOrder = "asc" | "desc";
/** Tri-state select value: "" = any, "true" / "false" = filtered. */
export type TriState = "" | "true" | "false";

export interface SelectOption {
  value: string;
  label: string;
}

export const DOCUMENT_STATUS_OPTIONS: readonly SelectOption[] = [
  { value: "queued", label: "Queued" },
  { value: "processing", label: "Processing" },
  { value: "completed", label: "Completed" },
  { value: "failed", label: "Failed" },
];

export const DOCUMENT_TYPE_OPTIONS: readonly SelectOption[] = [
  { value: "invoice", label: "Invoice" },
  { value: "receipt", label: "Receipt" },
  { value: "spreadsheet_invoice", label: "Spreadsheet invoice" },
  { value: "other", label: "Other" },
  { value: "unknown", label: "Unknown" },
];

/** Whitelist mirrored from GET /documents (`_SORT_COLUMNS` in the API). */
export const SORT_FIELDS: readonly DocumentSort[] = [
  "created_at",
  "updated_at",
  "total",
  "supplier_name",
  "invoice_date",
  "status",
  "filename",
];

export const DOCUMENT_SORT_OPTIONS: readonly { value: DocumentSort; label: string }[] = [
  { value: "created_at", label: "Created date" },
  { value: "updated_at", label: "Updated date" },
  { value: "invoice_date", label: "Invoice date" },
  { value: "total", label: "Total (incl. tax)" },
  { value: "supplier_name", label: "Supplier" },
  { value: "filename", label: "Filename" },
  { value: "status", label: "Status" },
];

export const PAGE_SIZES = [25, 50, 100] as const;
export const DEFAULT_PAGE_SIZE = 25;
export const DEFAULT_SORT: DocumentSort = "created_at";
export const DEFAULT_ORDER: SortOrder = "desc";

const SORT_SET = new Set<string>(SORT_FIELDS);
const STATUS_SET = new Set<string>(DOCUMENT_STATUS_OPTIONS.map((o) => o.value));
const DOC_TYPE_SET = new Set<string>(DOCUMENT_TYPE_OPTIONS.map((o) => o.value));
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

// ---------------------------------------------------------------------------
// State shape
// ---------------------------------------------------------------------------

export interface DocumentsQueryState {
  status: string;
  doc_type: string;
  needs_review: TriState;
  supplier: string;
  currency: string;
  has_findings: TriState;
  validation_rule: string;
  invoice_date_from: string;
  invoice_date_to: string;
  total_min: string;
  total_max: string;
  created_from: string;
  created_to: string;
  batch_id: string;
  sort: DocumentSort;
  order: SortOrder;
  limit: number;
  offset: number;
}

export type FilterKey =
  | "status"
  | "doc_type"
  | "needs_review"
  | "supplier"
  | "currency"
  | "has_findings"
  | "validation_rule"
  | "invoice_date_from"
  | "invoice_date_to"
  | "total_min"
  | "total_max"
  | "created_from"
  | "created_to"
  | "batch_id";

export type FilterPatch = Partial<Record<FilterKey, string>>;

export const FILTER_KEYS: readonly FilterKey[] = [
  "status",
  "doc_type",
  "needs_review",
  "supplier",
  "currency",
  "has_findings",
  "validation_rule",
  "invoice_date_from",
  "invoice_date_to",
  "total_min",
  "total_max",
  "created_from",
  "created_to",
  "batch_id",
];

export const DEFAULT_DOCUMENTS_QUERY: Readonly<DocumentsQueryState> = Object.freeze({
  status: "",
  doc_type: "",
  needs_review: "",
  supplier: "",
  currency: "",
  has_findings: "",
  validation_rule: "",
  invoice_date_from: "",
  invoice_date_to: "",
  total_min: "",
  total_max: "",
  created_from: "",
  created_to: "",
  batch_id: "",
  sort: DEFAULT_SORT,
  order: DEFAULT_ORDER,
  limit: DEFAULT_PAGE_SIZE,
  offset: 0,
});

// ---------------------------------------------------------------------------
// URL <-> state
// ---------------------------------------------------------------------------

function readTrimmed(params: URLSearchParams, key: string): string {
  return (params.get(key) ?? "").trim();
}

function readDateParam(params: URLSearchParams, key: string): string {
  const value = readTrimmed(params, key);
  return DATE_RE.test(value) ? value : "";
}

function readAmountParam(params: URLSearchParams, key: string): string {
  const value = readTrimmed(params, key);
  if (!value) return "";
  return Number.isFinite(Number(value)) ? value : "";
}

function readTriState(params: URLSearchParams, key: string): TriState {
  const value = readTrimmed(params, key).toLowerCase();
  return value === "true" || value === "false" ? value : "";
}

/** Parse URL search params into a validated query state (unknown values fall back to defaults). */
export function parseDocumentsSearchParams(
  search: URLSearchParams | string,
): DocumentsQueryState {
  const params = typeof search === "string" ? new URLSearchParams(search) : search;

  const status = readTrimmed(params, "status");
  const docType = readTrimmed(params, "doc_type");
  const rule = readTrimmed(params, "validation_rule");
  const sortRaw = readTrimmed(params, "sort") as DocumentSort;
  const orderRaw = readTrimmed(params, "order").toLowerCase();
  const limitNum = Number(readTrimmed(params, "limit"));
  const offsetRaw = readTrimmed(params, "offset");
  const offsetNum = /^\d+$/.test(offsetRaw) ? Number(offsetRaw) : 0;

  return {
    status: STATUS_SET.has(status) ? status : "",
    doc_type: DOC_TYPE_SET.has(docType) ? docType : "",
    needs_review: readTriState(params, "needs_review"),
    supplier: readTrimmed(params, "supplier"),
    currency: readTrimmed(params, "currency"),
    has_findings: readTriState(params, "has_findings"),
    validation_rule: Object.prototype.hasOwnProperty.call(RULE_LABELS, rule) ? rule : "",
    invoice_date_from: readDateParam(params, "invoice_date_from"),
    invoice_date_to: readDateParam(params, "invoice_date_to"),
    total_min: readAmountParam(params, "total_min"),
    total_max: readAmountParam(params, "total_max"),
    created_from: readDateParam(params, "created_from"),
    created_to: readDateParam(params, "created_to"),
    batch_id: readTrimmed(params, "batch_id"),
    sort: SORT_SET.has(sortRaw) ? sortRaw : DEFAULT_SORT,
    order: orderRaw === "asc" || orderRaw === "desc" ? orderRaw : DEFAULT_ORDER,
    limit: (PAGE_SIZES as readonly number[]).includes(limitNum) ? limitNum : DEFAULT_PAGE_SIZE,
    offset: Number.isFinite(offsetNum) && offsetNum > 0 ? Math.floor(offsetNum) : 0,
  };
}

/** Serialize state to URL search params, omitting defaults so deep links stay short. */
export function toSearchParams(state: DocumentsQueryState): URLSearchParams {
  const params = new URLSearchParams();
  for (const key of FILTER_KEYS) {
    const value = state[key];
    if (value) params.set(key, value);
  }
  if (state.sort !== DEFAULT_SORT) params.set("sort", state.sort);
  if (state.order !== DEFAULT_ORDER) params.set("order", state.order);
  if (state.limit !== DEFAULT_PAGE_SIZE) params.set("limit", String(state.limit));
  if (state.offset > 0) params.set("offset", String(state.offset));
  return params;
}

// ---------------------------------------------------------------------------
// API / export params
// ---------------------------------------------------------------------------

function readAmount(state: DocumentsQueryState, key: "total_min" | "total_max"): string | null {
  const value = state[key].trim();
  if (!value || !Number.isFinite(Number(value))) return null;
  return value;
}

/** Build the typed query params for `api.listDocuments` (empty filters omitted). */
export function toApiParams(state: DocumentsQueryState): DocumentListParams {
  const params: DocumentListParams = {
    sort: state.sort,
    order: state.order,
    limit: state.limit,
    offset: state.offset,
  };
  if (state.status) params.status = state.status;
  if (state.doc_type) params.doc_type = state.doc_type;
  if (state.needs_review !== "") params.needs_review = state.needs_review === "true";
  const supplier = state.supplier.trim();
  if (supplier) params.supplier = supplier;
  const currency = state.currency.trim().toUpperCase();
  if (currency) params.currency = currency;
  if (state.has_findings !== "") params.has_findings = state.has_findings === "true";
  if (state.validation_rule) params.validation_rule = state.validation_rule;
  if (state.invoice_date_from) params.invoice_date_from = state.invoice_date_from;
  if (state.invoice_date_to) params.invoice_date_to = state.invoice_date_to;
  const totalMin = readAmount(state, "total_min");
  if (totalMin !== null) params.total_min = totalMin;
  const totalMax = readAmount(state, "total_max");
  if (totalMax !== null) params.total_max = totalMax;
  if (state.created_from) params.created_from = state.created_from;
  if (state.created_to) params.created_to = state.created_to;
  const batchId = state.batch_id.trim();
  if (batchId) params.batch_id = batchId;
  return params;
}

/** Build the POST /export body: current active filters + the chosen format. */
export function toExportBody(state: DocumentsQueryState, format: ExportFormat): ExportIn {
  const body: ExportIn = { format };
  if (state.status) body.status = state.status;
  if (state.doc_type) body.doc_type = state.doc_type;
  if (state.needs_review !== "") body.needs_review = state.needs_review === "true";
  const supplier = state.supplier.trim();
  if (supplier) body.supplier = supplier;
  const currency = state.currency.trim().toUpperCase();
  if (currency) body.currency = currency;
  if (state.has_findings !== "") body.has_findings = state.has_findings === "true";
  if (state.validation_rule) body.validation_rule = state.validation_rule;
  if (state.invoice_date_from) body.invoice_date_from = state.invoice_date_from;
  if (state.invoice_date_to) body.invoice_date_to = state.invoice_date_to;
  const totalMin = readAmount(state, "total_min");
  if (totalMin !== null) body.total_min = totalMin;
  const totalMax = readAmount(state, "total_max");
  if (totalMax !== null) body.total_max = totalMax;
  if (state.created_from) body.created_from = state.created_from;
  if (state.created_to) body.created_to = state.created_to;
  const batchId = state.batch_id.trim();
  if (batchId) body.batch_id = batchId;
  return body;
}

/** Fallback filename when the server omits Content-Disposition. */
export function exportFallbackFilename(format: ExportFormat): string {
  return `ledgerlens-documents.${format}`;
}

// ---------------------------------------------------------------------------
// Filter counts, chips, mutations
// ---------------------------------------------------------------------------

/** Number of active filter fields (excludes sort, order, limit and offset). */
export function countActiveFilters(state: DocumentsQueryState): number {
  let count = 0;
  for (const key of FILTER_KEYS) {
    if (state[key].trim() !== "") count += 1;
  }
  return count;
}

export function hasActiveFilters(state: DocumentsQueryState): boolean {
  return countActiveFilters(state) > 0;
}

export interface FilterChip {
  key: FilterKey;
  label: string;
  value: string;
}

/** Human-readable chips for every active filter, in form order. */
export function activeFilterChips(state: DocumentsQueryState): FilterChip[] {
  const chips: FilterChip[] = [];
  const push = (key: FilterKey, label: string, value: string) => {
    const trimmed = value.trim();
    if (trimmed) chips.push({ key, label, value: trimmed });
  };
  if (state.status) push("status", "Status", documentStatusLabel(state.status));
  if (state.doc_type) push("doc_type", "Type", docTypeLabel(state.doc_type));
  if (state.needs_review !== "") push("needs_review", "Needs review", state.needs_review === "true" ? "Yes" : "No");
  if (state.has_findings !== "") push("has_findings", "Open findings", state.has_findings === "true" ? "Yes" : "No");
  if (state.supplier.trim()) push("supplier", "Supplier", state.supplier);
  if (state.currency.trim()) push("currency", "Currency", state.currency.trim().toUpperCase());
  if (state.validation_rule) push("validation_rule", "Rule", ruleLabel(state.validation_rule));
  if (state.invoice_date_from) push("invoice_date_from", "Invoice date from", fmtDate(state.invoice_date_from));
  if (state.invoice_date_to) push("invoice_date_to", "Invoice date to", fmtDate(state.invoice_date_to));
  if (state.total_min.trim()) push("total_min", "Total min", state.total_min);
  if (state.total_max.trim()) push("total_max", "Total max", state.total_max);
  if (state.created_from) push("created_from", "Created from", fmtDate(state.created_from));
  if (state.created_to) push("created_to", "Created to", fmtDate(state.created_to));
  if (state.batch_id.trim()) push("batch_id", "Batch", state.batch_id);
  return chips;
}

/** Apply a filter change and jump back to the first page. */
export function updateFilters(state: DocumentsQueryState, patch: FilterPatch): DocumentsQueryState {
  const next: DocumentsQueryState = { ...state, offset: 0 };
  const setText = (key: Exclude<FilterKey, "needs_review" | "has_findings">) => {
    const value = patch[key];
    if (value !== undefined) next[key] = value;
  };
  setText("status");
  setText("doc_type");
  setText("supplier");
  setText("currency");
  setText("validation_rule");
  setText("invoice_date_from");
  setText("invoice_date_to");
  setText("total_min");
  setText("total_max");
  setText("created_from");
  setText("created_to");
  setText("batch_id");
  const nextNeedsReview = patch.needs_review;
  if (nextNeedsReview !== undefined) {
    next.needs_review =
      nextNeedsReview === "true" || nextNeedsReview === "false" ? nextNeedsReview : "";
  }
  const nextHasFindings = patch.has_findings;
  if (nextHasFindings !== undefined) {
    next.has_findings =
      nextHasFindings === "true" || nextHasFindings === "false" ? nextHasFindings : "";
  }
  return next;
}

/** Apply a sort/order/limit/offset change; offset resets unless explicitly provided. */
export function updatePaging(
  state: DocumentsQueryState,
  patch: { sort?: DocumentSort; order?: SortOrder; limit?: number; offset?: number },
): DocumentsQueryState {
  const next: DocumentsQueryState = { ...state, ...patch };
  next.offset = patch.offset !== undefined ? Math.max(0, Math.floor(patch.offset)) : 0;
  return next;
}

/** Clear every filter but keep the current sort and page size. */
export function clearAllFilters(state: DocumentsQueryState): DocumentsQueryState {
  return {
    ...state,
    status: "",
    doc_type: "",
    needs_review: "",
    supplier: "",
    currency: "",
    has_findings: "",
    validation_rule: "",
    invoice_date_from: "",
    invoice_date_to: "",
    total_min: "",
    total_max: "",
    created_from: "",
    created_to: "",
    batch_id: "",
    offset: 0,
  };
}

/** Clear one filter and jump back to the first page. */
export function clearFilter(state: DocumentsQueryState, key: FilterKey): DocumentsQueryState {
  const next: DocumentsQueryState = { ...state, offset: 0 };
  switch (key) {
    case "status":
      next.status = "";
      break;
    case "doc_type":
      next.doc_type = "";
      break;
    case "needs_review":
      next.needs_review = "";
      break;
    case "supplier":
      next.supplier = "";
      break;
    case "currency":
      next.currency = "";
      break;
    case "has_findings":
      next.has_findings = "";
      break;
    case "validation_rule":
      next.validation_rule = "";
      break;
    case "invoice_date_from":
      next.invoice_date_from = "";
      break;
    case "invoice_date_to":
      next.invoice_date_to = "";
      break;
    case "total_min":
      next.total_min = "";
      break;
    case "total_max":
      next.total_max = "";
      break;
    case "created_from":
      next.created_from = "";
      break;
    case "created_to":
      next.created_to = "";
      break;
    case "batch_id":
      next.batch_id = "";
      break;
  }
  return next;
}

// ---------------------------------------------------------------------------
// Sorting
// ---------------------------------------------------------------------------

/** Text columns read best A→Z; dates and amounts read best newest/largest first. */
export function defaultOrderForSort(sort: DocumentSort): SortOrder {
  return sort === "supplier_name" || sort === "filename" || sort === "status" ? "asc" : "desc";
}

/**
 * Header-click behaviour: clicking the active column flips direction; a new
 * column uses its natural default direction. Resets to the first page.
 */
export function toggleSort(state: DocumentsQueryState, column: DocumentSort): DocumentsQueryState {
  if (state.sort === column) {
    return { ...state, order: state.order === "asc" ? "desc" : "asc", offset: 0 };
  }
  return { ...state, sort: column, order: defaultOrderForSort(column), offset: 0 };
}

export function ariaSortFor(
  state: Pick<DocumentsQueryState, "sort" | "order">,
  column: DocumentSort,
): "ascending" | "descending" | "none" {
  if (state.sort !== column) return "none";
  return state.order === "asc" ? "ascending" : "descending";
}

// ---------------------------------------------------------------------------
// Display helpers
// ---------------------------------------------------------------------------

/** 1-based inclusive range for "Showing X–Y of Z"; 0–0 when empty. */
export function describeRange(
  offset: number,
  itemCount: number,
  total: number,
): { from: number; to: number } {
  if (itemCount <= 0 || total <= 0) return { from: 0, to: 0 };
  const from = offset + 1;
  const to = Math.min(total, offset + itemCount);
  return { from, to };
}

/** Pages for PDFs/images, sheets for spreadsheets, em dash when unknown. */
export function pageCountText(
  doc: Pick<DocumentSummary, "page_count" | "sheet_count">,
): string {
  const count = doc.page_count ?? doc.sheet_count;
  if (count === null || count === undefined || Number.isNaN(count)) return "—";
  return fmtNumber(count);
}

export interface DocumentRowIdentity {
  /** Lead identity: supplier when known, otherwise filename (never an em dash). */
  primary: string;
  /** Invoice number and/or filename for the secondary line; null when nothing else adds context. */
  secondary: string | null;
  invoiceNumber: string | null;
  filename: string;
}

const textOrEmpty = (value: string | null | undefined): string => (value ?? "").trim();

/**
 * Row identity for the documents table and narrow cards:
 * - primary = supplier name, else filename, else "Untitled document"
 * - secondary = invoice number, then filename only when the supplier is primary
 *   (so a filename-primary row never repeats its filename).
 */
export function documentRowIdentity(
  doc: Pick<DocumentSummary, "supplier_name" | "invoice_number" | "filename" | "original_filename">,
): DocumentRowIdentity {
  const supplier = textOrEmpty(doc.supplier_name);
  const filename = textOrEmpty(doc.filename) || textOrEmpty(doc.original_filename);
  const invoiceNumber = textOrEmpty(doc.invoice_number) || null;
  const primary = supplier || filename || "Untitled document";
  const parts: string[] = [];
  if (invoiceNumber) parts.push(invoiceNumber);
  if (supplier && filename) parts.push(filename);
  return {
    primary,
    secondary: parts.length > 0 ? parts.join(" · ") : null,
    invoiceNumber,
    filename,
  };
}

/** Review-state words for a list row ("Possible duplicate" wins over "Needs review"). */
export function documentReviewReason(
  doc: Pick<DocumentSummary, "is_near_duplicate" | "needs_review" | "review_status">,
): string {
  if (doc.is_near_duplicate) return "Possible duplicate";
  if (doc.needs_review) return "Needs review";
  return reviewStatusLabel(doc.review_status);
}
