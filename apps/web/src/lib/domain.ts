/**
 * Domain vocabulary and helpers (RESEARCH.md §2.1, §2.3, §2.4, §4).
 * Keep one label per concept across tables, detail screens and filters.
 */

export const DEFAULT_CONFIDENCE_THRESHOLD = 0.8;

export type ConfidenceLevel = "high" | "review" | "none";

export interface ConfidenceBand {
  level: ConfidenceLevel;
  label: "High confidence" | "Check this" | "No confidence";
  percent: number | null;
}

/** Bucket a 0..1 confidence score against the review threshold. */
export function confidenceBand(
  score: number | null | undefined,
  threshold: number = DEFAULT_CONFIDENCE_THRESHOLD,
): ConfidenceBand {
  if (score === null || score === undefined || Number.isNaN(score)) {
    return { level: "none", label: "No confidence", percent: null };
  }
  const clamped = Math.max(0, Math.min(1, score));
  const percent = Math.round(clamped * 100);
  if (clamped >= threshold) {
    return { level: "high", label: "High confidence", percent };
  }
  return { level: "review", label: "Check this", percent };
}

function titleCase(value: string): string {
  return value
    .replace(/[_-]+/g, " ")
    .toLowerCase()
    .replace(/\b\w/g, (char) => char.toUpperCase())
    .trim();
}

// ---------------------------------------------------------------------------
// Document / review / job statuses
// ---------------------------------------------------------------------------

export const DOCUMENT_STATUS_LABELS: Readonly<Record<string, string>> = {
  queued: "Queued",
  processing: "Processing",
  completed: "Completed",
  failed: "Failed",
};

export function documentStatusLabel(status: string | null | undefined): string {
  if (!status) return "—";
  return DOCUMENT_STATUS_LABELS[status] ?? titleCase(status);
}

export const REVIEW_STATUS_LABELS: Readonly<Record<string, string>> = {
  pending: "Needs review",
  in_review: "In review",
  approved: "Approved",
  auto_approved: "Auto-approved",
};

export function reviewStatusLabel(status: string | null | undefined): string {
  if (!status) return "—";
  return REVIEW_STATUS_LABELS[status] ?? titleCase(status);
}

export function isDocumentProcessing(status: string | null | undefined): boolean {
  return status === "queued" || status === "processing";
}

export const JOB_STATUS_LABELS: Readonly<Record<string, string>> = {
  queued: "Queued",
  processing: "Processing",
  running: "Processing",
  started: "Processing",
  succeeded: "Succeeded",
  success: "Succeeded",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
  canceled: "Cancelled",
  retrying: "Retrying",
};

export function jobStatusLabel(status: string | null | undefined): string {
  if (!status) return "—";
  return JOB_STATUS_LABELS[status] ?? titleCase(status);
}

export const JOB_TYPE_LABELS: Readonly<Record<string, string>> = {
  process: "Process document",
  reprocess: "Reprocess document",
};

export function jobTypeLabel(type: string | null | undefined): string {
  if (!type) return "—";
  return JOB_TYPE_LABELS[type] ?? titleCase(type);
}

// ---------------------------------------------------------------------------
// Severity
// ---------------------------------------------------------------------------

export const SEVERITY_LABELS: Readonly<Record<string, string>> = {
  error: "Error",
  warning: "Warning",
  info: "Info",
};

export function severityLabel(severity: string | null | undefined): string {
  if (!severity) return "—";
  return SEVERITY_LABELS[severity.toLowerCase()] ?? titleCase(severity);
}

// ---------------------------------------------------------------------------
// Validation rule codes (spec §8 registry / FR-3.2)
// ---------------------------------------------------------------------------

export const RULE_LABELS: Readonly<Record<string, string>> = {
  MISSING_REQUIRED_FIELD: "Missing required field",
  INVALID_FIELD_FORMAT: "Invalid field format",
  DATE_OUT_OF_RANGE: "Date out of range",
  LINE_ITEM_MATH: "Line total doesn't match",
  SUBTOTAL_MISMATCH: "Subtotal doesn't match line items",
  TOTAL_MISMATCH: "Total doesn't add up",
  TAX_RATE_MISMATCH: "Tax rate doesn't match",
  INCOMPLETE_TOTALS: "Totals incomplete",
  DUPLICATE_INVOICE: "Duplicate invoice",
  POSSIBLE_DUPLICATE: "Possible duplicate",
  DUPLICATE_FILE: "Duplicate file",
  DUPLICATE_LINE_ITEM: "Duplicate line item",
  CURRENCY_MISSING: "Currency missing",
  LOW_CONFIDENCE_FIELD: "Low confidence",
  LOW_OCR_QUALITY: "Low scan quality",
  UNREADABLE_PAGES: "Unreadable pages",
  NO_EXTRACTION: "No data extracted",
  CROSS_DOC_MISMATCH: "Doesn't match related document",
};

export function ruleLabel(ruleCode: string | null | undefined): string {
  if (!ruleCode) return "Validation finding";
  return RULE_LABELS[ruleCode] ?? titleCase(ruleCode);
}

// ---------------------------------------------------------------------------
// Canonical field labels
// ---------------------------------------------------------------------------

export const FIELD_LABELS: Readonly<Record<string, string>> = {
  document_type: "Document type",
  invoice_number: "Invoice number",
  invoice_date: "Invoice date",
  due_date: "Due date",
  supplier_name: "Supplier",
  customer_name: "Customer",
  supplier_address: "Supplier address",
  customer_address: "Customer address",
  supplier_tax_id: "Supplier tax ID",
  customer_tax_id: "Customer tax ID",
  currency: "Currency",
  subtotal: "Subtotal (excl. tax)",
  tax: "Tax",
  total: "Total (incl. tax)",
  line_items: "Line items",
  payment_terms: "Payment terms",
  purchase_order: "Purchase order",
  // Line-item subfields
  description: "Description",
  quantity: "Qty",
  unit_price: "Unit price",
  tax_rate: "Tax rate",
  amount: "Line total",
};

const LINE_ITEM_KEY_RE = /^line_items\.\d+\.(.+)$/;
const LINE_ITEM_INDEX_RE = /^line_items\.(\d+)$/;

export function fieldLabel(field: string | null | undefined): string {
  if (!field) return "Record";
  const direct = FIELD_LABELS[field];
  if (direct) return direct;
  const sub = LINE_ITEM_KEY_RE.exec(field);
  if (sub) {
    const subLabel = FIELD_LABELS[sub[1]];
    if (subLabel) return `${subLabel} (line item)`;
  }
  const indexed = LINE_ITEM_INDEX_RE.exec(field);
  if (indexed) return `Line item ${Number(indexed[1]) + 1}`;
  if (/^pages\.\d+$/.test(field)) return `Page ${field.split(".")[1]}`;
  return titleCase(field);
}

// ---------------------------------------------------------------------------
// Document types
// ---------------------------------------------------------------------------

export const DOC_TYPE_LABELS: Readonly<Record<string, string>> = {
  invoice: "Invoice",
  receipt: "Receipt",
  spreadsheet_invoice: "Spreadsheet invoice",
  other: "Other",
  unknown: "Unknown",
};

export function docTypeLabel(docType: string | null | undefined): string {
  if (!docType) return "—";
  return DOC_TYPE_LABELS[docType] ?? titleCase(docType);
}

// ---------------------------------------------------------------------------
// Processing stages & progress stepper
// ---------------------------------------------------------------------------

export const STAGE_LABELS: Readonly<Record<string, string>> = {
  queued: "Queued",
  extracting_text: "Extracting text",
  ocr: "Reading scanned pages",
  extracting_fields: "Extracting fields",
  validating: "Validating",
  indexing: "Indexing",
  done: "Done",
  completed: "Completed",
  failed: "Failed",
};

export function stageLabel(stage: string | null | undefined): string {
  if (!stage) return "—";
  return STAGE_LABELS[stage] ?? titleCase(stage);
}

export interface ProgressStep {
  key: string;
  label: string;
  /** Backend stage strings that map to this step. */
  stages: readonly string[];
}

/** Ordered steps shown in the upload progress stepper. */
export const PROGRESS_STEPS: readonly ProgressStep[] = [
  { key: "queued", label: "Queued", stages: ["queued"] },
  {
    key: "extracting_text",
    label: "Extracting text",
    stages: ["extracting_text", "ocr"],
  },
  {
    key: "extracting_fields",
    label: "Extracting fields",
    stages: ["extracting_fields"],
  },
  { key: "validating", label: "Validating", stages: ["validating"] },
  { key: "indexing", label: "Indexing", stages: ["indexing"] },
];

/**
 * Index into PROGRESS_STEPS for a backend stage. `done` (or `completed`)
 * returns PROGRESS_STEPS.length (all steps done); unknown stages return -1.
 */
export function progressStepIndex(stage: string | null | undefined): number {
  if (!stage) return -1;
  if (stage === "done" || stage === "completed") return PROGRESS_STEPS.length;
  if (stage === "failed") return -1;
  return PROGRESS_STEPS.findIndex((step) => step.stages.includes(stage));
}

// ---------------------------------------------------------------------------
// Search mode labels
// ---------------------------------------------------------------------------

export const SEARCH_MODE_LABELS: Readonly<Record<string, string>> = {
  keyword: "Keyword",
  semantic: "Semantic (meaning)",
  hybrid: "Hybrid",
};

export function searchModeLabel(mode: string | null | undefined): string {
  if (!mode) return "Hybrid";
  return SEARCH_MODE_LABELS[mode] ?? titleCase(mode);
}

export const SEARCH_MODE_HINTS: Readonly<Record<string, string>> = {
  keyword: "Exact words and invoice numbers (BM25).",
  semantic: "Matches meaning, even with different wording.",
  hybrid: "Combines keyword and meaning, then reranks the best matches.",
};

// ---------------------------------------------------------------------------
// Reconciliation labels
// ---------------------------------------------------------------------------

export const RECONCILIATION_STATUS_LABELS: Readonly<Record<string, string>> = {
  matched: "Matched",
  partial: "Partial match",
  mismatched: "Mismatched",
  error: "Couldn't compare",
};

export function reconciliationStatusLabel(status: string | null | undefined): string {
  if (!status) return "—";
  return RECONCILIATION_STATUS_LABELS[status] ?? titleCase(status);
}
