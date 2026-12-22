import { describe, expect, it } from "vitest";
import {
  DEFAULT_CONFIDENCE_THRESHOLD,
  DOCUMENT_STATUS_LABELS,
  FIELD_LABELS,
  PROGRESS_STEPS,
  REVIEW_STATUS_LABELS,
  RULE_LABELS,
  confidenceBand,
  docTypeLabel,
  documentStatusLabel,
  fieldLabel,
  isDocumentProcessing,
  jobStatusLabel,
  progressStepIndex,
  reviewStatusLabel,
  ruleLabel,
  severityLabel,
  stageLabel,
} from "./domain";

describe("confidenceBand", () => {
  it("uses the 0.8 review threshold by default", () => {
    expect(DEFAULT_CONFIDENCE_THRESHOLD).toBe(0.8);
    expect(confidenceBand(0.92)).toEqual({
      level: "high",
      label: "High confidence",
      percent: 92,
    });
    expect(confidenceBand(0.8)).toEqual({
      level: "high",
      label: "High confidence",
      percent: 80,
    });
    expect(confidenceBand(0.79)).toEqual({
      level: "review",
      label: "Check this",
      percent: 79,
    });
    expect(confidenceBand(0.61)).toEqual({
      level: "review",
      label: "Check this",
      percent: 61,
    });
  });

  it("returns the no-confidence band for missing scores", () => {
    expect(confidenceBand(null)).toEqual({
      level: "none",
      label: "No confidence",
      percent: null,
    });
    expect(confidenceBand(undefined)).toEqual({
      level: "none",
      label: "No confidence",
      percent: null,
    });
    expect(confidenceBand(Number.NaN).level).toBe("none");
  });

  it("respects a custom threshold", () => {
    expect(confidenceBand(0.7, 0.7).level).toBe("high");
    expect(confidenceBand(0.69, 0.7).level).toBe("review");
  });
});

describe("status labels", () => {
  it("maps every document status", () => {
    expect(Object.keys(DOCUMENT_STATUS_LABELS).sort()).toEqual([
      "completed",
      "failed",
      "processing",
      "queued",
    ]);
    expect(documentStatusLabel("queued")).toBe("Queued");
    expect(documentStatusLabel("processing")).toBe("Processing");
    expect(documentStatusLabel("completed")).toBe("Completed");
    expect(documentStatusLabel("failed")).toBe("Failed");
    expect(documentStatusLabel(null)).toBe("—");
  });

  it("maps every backend review status", () => {
    expect(REVIEW_STATUS_LABELS.pending).toBe("Needs review");
    expect(reviewStatusLabel("approved")).toBe("Approved");
    expect(reviewStatusLabel("auto_approved")).toBe("Auto-approved");
    expect(reviewStatusLabel("pending")).toBe("Needs review");
  });

  it("identifies processing documents", () => {
    expect(isDocumentProcessing("queued")).toBe(true);
    expect(isDocumentProcessing("processing")).toBe(true);
    expect(isDocumentProcessing("completed")).toBe(false);
    expect(isDocumentProcessing("failed")).toBe(false);
    expect(isDocumentProcessing(null)).toBe(false);
  });

  it("maps job statuses", () => {
    expect(jobStatusLabel("queued")).toBe("Queued");
    expect(jobStatusLabel("succeeded")).toBe("Succeeded");
    expect(jobStatusLabel("failed")).toBe("Failed");
  });
});

describe("rule labels", () => {
  const CODES = [
    "MISSING_REQUIRED_FIELD",
    "CURRENCY_MISSING",
    "INVALID_FIELD_FORMAT",
    "DATE_OUT_OF_RANGE",
    "LINE_ITEM_MATH",
    "SUBTOTAL_MISMATCH",
    "TOTAL_MISMATCH",
    "INCOMPLETE_TOTALS",
    "TAX_RATE_MISMATCH",
    "DUPLICATE_INVOICE",
    "POSSIBLE_DUPLICATE",
    "DUPLICATE_FILE",
    "DUPLICATE_LINE_ITEM",
    "LOW_CONFIDENCE_FIELD",
    "LOW_OCR_QUALITY",
    "UNREADABLE_PAGES",
    "NO_EXTRACTION",
    "CROSS_DOC_MISMATCH",
  ];

  it("has a human label for every backend rule code", () => {
    for (const code of CODES) {
      expect(RULE_LABELS[code], code).toBeTruthy();
      expect(ruleLabel(code)).toBe(RULE_LABELS[code]);
      expect(ruleLabel(code)).not.toContain("_");
    }
    expect(Object.keys(RULE_LABELS).sort()).toEqual([...CODES].sort());
  });

  it("falls back gracefully", () => {
    expect(ruleLabel(null)).toBe("Validation finding");
    expect(ruleLabel("MADE_UP_RULE")).toBe("Made Up Rule");
  });

  it("labels severities", () => {
    expect(severityLabel("error")).toBe("Error");
    expect(severityLabel("warning")).toBe("Warning");
    expect(severityLabel("info")).toBe("Info");
  });
});

describe("field and doc type labels", () => {
  it("uses the research vocabulary for canonical fields", () => {
    expect(fieldLabel("invoice_number")).toBe("Invoice number");
    expect(fieldLabel("invoice_date")).toBe("Invoice date");
    expect(fieldLabel("due_date")).toBe("Due date");
    expect(fieldLabel("supplier_name")).toBe("Supplier");
    expect(fieldLabel("customer_name")).toBe("Customer");
    expect(fieldLabel("supplier_address")).toBe("Supplier address");
    expect(fieldLabel("customer_address")).toBe("Customer address");
    expect(fieldLabel("supplier_tax_id")).toBe("Supplier tax ID");
    expect(fieldLabel("currency")).toBe("Currency");
    expect(fieldLabel("subtotal")).toBe("Subtotal (excl. tax)");
    expect(fieldLabel("tax")).toBe("Tax");
    expect(fieldLabel("total")).toBe("Total (incl. tax)");
    expect(fieldLabel("line_items")).toBe("Line items");
    expect(fieldLabel("description")).toBe("Description");
    expect(fieldLabel("quantity")).toBe("Qty");
    expect(fieldLabel("unit_price")).toBe("Unit price");
    expect(fieldLabel("amount")).toBe("Line total");
  });

  it("covers every canonical key", () => {
    for (const key of [
      "document_type",
      "invoice_number",
      "invoice_date",
      "due_date",
      "supplier_name",
      "customer_name",
      "supplier_address",
      "customer_address",
      "supplier_tax_id",
      "customer_tax_id",
      "currency",
      "subtotal",
      "tax",
      "total",
      "line_items",
      "description",
      "quantity",
      "unit_price",
      "tax_rate",
      "amount",
    ]) {
      expect(FIELD_LABELS[key], key).toBeTruthy();
    }
  });

  it("handles line-item paths and unknown fields", () => {
    expect(fieldLabel("line_items.0.amount")).toBe("Line total (line item)");
    expect(fieldLabel("line_items.2")).toBe("Line item 3");
    expect(fieldLabel(null)).toBe("Record");
  });

  it("labels document types", () => {
    expect(docTypeLabel("invoice")).toBe("Invoice");
    expect(docTypeLabel("receipt")).toBe("Receipt");
    expect(docTypeLabel("spreadsheet_invoice")).toBe("Spreadsheet invoice");
    expect(docTypeLabel("unknown")).toBe("Unknown");
    expect(docTypeLabel(null)).toBe("—");
  });
});

describe("processing stages", () => {
  it("maps the real backend stage strings", () => {
    expect(stageLabel("queued")).toBe("Queued");
    expect(stageLabel("extracting_text")).toBe("Extracting text");
    expect(stageLabel("extracting_fields")).toBe("Extracting fields");
    expect(stageLabel("validating")).toBe("Validating");
    expect(stageLabel("indexing")).toBe("Indexing");
    expect(stageLabel("done")).toBe("Done");
    expect(stageLabel("failed")).toBe("Failed");
  });

  it("exposes an ordered stepper with stage lookup", () => {
    expect(PROGRESS_STEPS.map((step) => step.label)).toEqual([
      "Queued",
      "Extracting text",
      "Extracting fields",
      "Validating",
      "Indexing",
    ]);
    expect(progressStepIndex("queued")).toBe(0);
    expect(progressStepIndex("extracting_text")).toBe(1);
    expect(progressStepIndex("validating")).toBe(3);
    expect(progressStepIndex("done")).toBe(PROGRESS_STEPS.length);
    expect(progressStepIndex("failed")).toBe(-1);
    expect(progressStepIndex("bogus")).toBe(-1);
  });
});
