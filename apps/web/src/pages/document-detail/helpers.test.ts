import { describe, expect, it } from "vitest";
import type {
  DocumentDetail,
  EvidenceEntry,
  Extraction,
  Finding,
  InvoiceData,
  LineItem,
  RecordOut,
} from "../../types";
import {
  buildExportPayload,
  buildExtractionPatch,
  clampRecordIndex,
  createDraftLineItem,
  draftsEqual,
  evidenceBbox,
  evidenceBoxesForPage,
  evidenceForField,
  evidencePage,
  exportFilename,
  extractionForRecord,
  fieldElementId,
  findingStatusLabel,
  firstEvidencePage,
  humanizeEventType,
  isValidIsoDate,
  isValidNumberText,
  lineItemMathMismatch,
  lineItemsDirty,
  parseDraft,
  parseNumberText,
  recordOptionLabel,
  sortFindings,
  validateDraft,
  type DraftLineItem,
  type DraftState,
} from "./helpers";

function baseData(overrides: Partial<InvoiceData> = {}): InvoiceData {
  return {
    document_type: "invoice",
    invoice_number: "INV-1042",
    invoice_date: "2026-03-27",
    due_date: "2026-04-26",
    supplier_name: "Acme Supply Co",
    customer_name: "Northwind Ltd",
    supplier_address: "1 Main St",
    customer_address: null,
    supplier_tax_id: null,
    customer_tax_id: null,
    currency: "USD",
    subtotal: 1000,
    tax: 80,
    total: 1080,
    line_items: [
      { description: "Widget", quantity: 2, unit_price: 500, amount: 1000, tax_rate: 8 },
    ],
    ...overrides,
  };
}

function draftRow(overrides: Partial<DraftLineItem> = {}): DraftLineItem {
  return {
    key: "row-test",
    description: "",
    quantity: "",
    unit_price: "",
    amount: "",
    tax_rate: "",
    hasTaxRate: false,
    ...overrides,
  };
}

describe("parseDraft", () => {
  it("maps nulls to empty strings and numbers to input text", () => {
    const draft = parseDraft(
      baseData({
        customer_address: null,
        supplier_tax_id: null,
        subtotal: 0,
        tax: null,
        total: 1210.5,
        currency: "usd",
        line_items: [
          { description: null, quantity: 3, unit_price: 0.1, amount: null, tax_rate: null },
        ],
      }),
    );
    expect(draft.fields.invoice_number).toBe("INV-1042");
    expect(draft.fields.customer_address).toBe("");
    expect(draft.fields.supplier_tax_id).toBe("");
    expect(draft.fields.subtotal).toBe("0");
    expect(draft.fields.tax).toBe("");
    expect(draft.fields.total).toBe("1210.5");
    expect(draft.fields.currency).toBe("USD");
    expect(draft.lineItems).toHaveLength(1);
    expect(draft.lineItems[0]).toMatchObject({
      key: "orig-0",
      description: "",
      quantity: "3",
      unit_price: "0.1",
      amount: "",
      tax_rate: "",
      hasTaxRate: true,
    });
  });

  it("tolerates missing line_items and missing tax_rate keys", () => {
    const data = baseData();
    (data as unknown as Record<string, unknown>).line_items = undefined;
    const draft = parseDraft(data);
    expect(draft.lineItems).toEqual([]);

    const draftWithTax = parseDraft(baseData({ line_items: [{ description: "x", quantity: 1, unit_price: 2, amount: 2 }] }));
    expect(draftWithTax.lineItems[0].hasTaxRate).toBe(false);
  });
});

describe("number parsing", () => {
  it("parses decimals and thousands separators, rejects junk", () => {
    expect(parseNumberText("1210")).toBe(1210);
    expect(parseNumberText(" 1,210.50 ")).toBe(1210.5);
    expect(parseNumberText("-3.25")).toBe(-3.25);
    expect(parseNumberText("")).toBeNull();
    expect(parseNumberText("12abc")).toBeNull();
    expect(parseNumberText("1.2.3")).toBeNull();
    expect(isValidNumberText("")).toBe(true);
    expect(isValidNumberText("1,200.00")).toBe(true);
    expect(isValidNumberText("abc")).toBe(false);
  });
});

describe("isValidIsoDate", () => {
  it("accepts real calendar dates and rejects impossible ones", () => {
    expect(isValidIsoDate("2026-03-27")).toBe(true);
    expect(isValidIsoDate("2024-02-29")).toBe(true);
    expect(isValidIsoDate("2026-02-29")).toBe(false);
    expect(isValidIsoDate("2026-02-30")).toBe(false);
    expect(isValidIsoDate("2026-13-01")).toBe(false);
    expect(isValidIsoDate("27/03/2026")).toBe(false);
    expect(isValidIsoDate("2026-3-7")).toBe(false);
    expect(isValidIsoDate("")).toBe(false);
  });
});

describe("validateDraft", () => {
  it("returns no errors for a valid draft", () => {
    const draft = parseDraft(baseData());
    expect(validateDraft(draft)).toEqual({});
  });

  it("validates dates, currency, numbers and text length", () => {
    const draft = parseDraft(baseData());
    draft.fields.invoice_date = "27/03/2026";
    draft.fields.due_date = "2026-02-30";
    draft.fields.currency = "US";
    draft.fields.total = "12abc";
    draft.fields.subtotal = "1,234.50";
    draft.fields.tax = "";
    draft.fields.supplier_tax_id = "X".repeat(65);
    draft.fields.document_type = "not-a-type";

    const errors = validateDraft(draft);
    expect(errors.invoice_date).toMatch(/YYYY-MM-DD/);
    expect(errors.due_date).toMatch(/YYYY-MM-DD/);
    expect(errors.currency).toMatch(/currency code/);
    expect(errors.total).toMatch(/number/i);
    expect(errors.subtotal).toBeUndefined();
    expect(errors.tax).toBeUndefined();
    expect(errors.supplier_tax_id).toMatch(/64 characters/);
    expect(errors.document_type).toMatch(/document type/i);
  });

  it("validates line item numbers with a per-line message", () => {
    const draft: DraftState = {
      fields: parseDraft(baseData()).fields,
      lineItems: [draftRow({ description: "Widget", quantity: "two", unit_price: "10", amount: "20" })],
    };
    const errors = validateDraft(draft);
    expect(errors["line_items.0.quantity"]).toBe("Enter Qty on line 1 as a number");
    expect(errors["line_items.0.amount"]).toBeUndefined();
  });
});

describe("buildExtractionPatch", () => {
  it("returns changed:false when nothing changed", () => {
    const original = baseData();
    const draft = parseDraft(original);
    const patch = buildExtractionPatch(original, draft);
    expect(patch).toEqual({ changed: false });
    expect(patch.fields).toBeUndefined();
    expect(patch.line_items).toBeUndefined();
  });

  it("treats numerically equal edits (formatting) as unchanged", () => {
    const original = baseData();
    const draft = parseDraft(original);
    draft.fields.total = "1,080.00";
    draft.fields.subtotal = "1000.0";
    draft.fields.currency = "usd";
    draft.fields.supplier_name = "  Acme   Supply Co ";
    const patch = buildExtractionPatch(original, draft);
    expect(patch.changed).toBe(false);
  });

  it("sends only changed fields, mapping empty strings to null and uppercasing currency", () => {
    const original = baseData();
    const draft = parseDraft(original);
    draft.fields.total = "1,210.50";
    draft.fields.tax = "";
    draft.fields.customer_name = "  New   Customer ";
    draft.fields.currency = "eur";
    draft.fields.invoice_date = "2026-04-01";

    const patch = buildExtractionPatch(original, draft);
    expect(patch.changed).toBe(true);
    expect(patch.fields).toEqual({
      total: 1210.5,
      tax: null,
      customer_name: "New Customer",
      currency: "EUR",
      invoice_date: "2026-04-01",
    });
    expect(patch.fields).not.toHaveProperty("invoice_number");
    expect(patch.fields).not.toHaveProperty("supplier_name");
    expect(patch.line_items).toBeUndefined();
  });

  it("includes document_type only when changed", () => {
    const original = baseData();
    const draft = parseDraft(original);
    draft.fields.document_type = "receipt";
    expect(buildExtractionPatch(original, draft).fields).toEqual({ document_type: "receipt" });
  });

  it("detects line item changes and drops blank rows", () => {
    const original = baseData();
    const draft = parseDraft(original);
    draft.lineItems[0] = { ...draft.lineItems[0], quantity: "3", amount: "1500" };
    draft.lineItems.push(createDraftLineItem()); // blank row -> dropped on save
    const patch = buildExtractionPatch(original, draft);
    expect(patch.changed).toBe(true);
    expect(patch.fields).toBeUndefined();
    expect(patch.line_items).toEqual([
      { description: "Widget", quantity: 3, unit_price: 500, amount: 1500, tax_rate: 8 },
    ]);
  });

  it("preserves tax_rate from the original row even when null", () => {
    const original = baseData({
      line_items: [{ description: "Thing", quantity: 1, unit_price: 10, amount: 10, tax_rate: null }],
    });
    const draft = parseDraft(original);
    draft.lineItems[0] = { ...draft.lineItems[0], amount: "12" };
    const patch = buildExtractionPatch(original, draft);
    expect(patch.line_items).toEqual([
      { description: "Thing", quantity: 1, unit_price: 10, amount: 12, tax_rate: null },
    ]);
  });

  it("omits tax_rate for rows that never had one", () => {
    const original = baseData({
      line_items: [{ description: "Thing", quantity: 1, unit_price: 10, amount: 10 }],
    });
    const draft = parseDraft(original);
    draft.lineItems[0] = { ...draft.lineItems[0], description: "Thing 2" };
    const patch = buildExtractionPatch(original, draft);
    expect(patch.line_items).toEqual([
      { description: "Thing 2", quantity: 1, unit_price: 10, amount: 10 },
    ]);
    expect(patch.line_items?.[0]).not.toHaveProperty("tax_rate");
  });

  it("sends added non-empty rows with tax_rate omitted and parses numbers", () => {
    const original = baseData({ line_items: [] });
    const draft = parseDraft(original);
    draft.lineItems = [
      draftRow({ key: "new", description: " Setup fee ", quantity: "1", unit_price: "1,200.50", amount: "1200.5" }),
    ];
    const patch = buildExtractionPatch(original, draft);
    expect(patch.changed).toBe(true);
    expect(patch.line_items).toEqual([
      { description: "Setup fee", quantity: 1, unit_price: 1200.5, amount: 1200.5 },
    ]);
  });

  it("sends changed fields and line items together", () => {
    const original = baseData();
    const draft = parseDraft(original);
    draft.fields.supplier_name = "Acme Ltd";
    draft.lineItems = [];
    const patch = buildExtractionPatch(original, draft);
    expect(patch.changed).toBe(true);
    expect(patch.fields).toEqual({ supplier_name: "Acme Ltd" });
    expect(patch.line_items).toEqual([]);
  });

  it("honours an explicit originalLineItems array", () => {
    const original = baseData({
      line_items: [{ description: "Widget", quantity: 2, unit_price: 500, amount: 1000, tax_rate: 8 }],
    });
    const draft = parseDraft(original);
    draft.lineItems[0] = { ...draft.lineItems[0], description: "Gadget" };
    const rawOriginal: LineItem[] = [{ description: "Widget", quantity: 2, unit_price: 500, amount: 1000, tax_rate: 8 }];
    const patch = buildExtractionPatch(original, draft, rawOriginal);
    expect(patch.line_items?.[0]).toMatchObject({ description: "Gadget", tax_rate: 8 });
  });
});

describe("lineItemsDirty", () => {
  it("is false for identical rows and blank extra rows", () => {
    const original: LineItem[] = [{ description: "A", quantity: 1, unit_price: 2, amount: 2, tax_rate: null }];
    const draft = [
      draftRow({ description: "A", quantity: "1", unit_price: "2", amount: "2", hasTaxRate: true }),
      draftRow({}),
    ];
    expect(lineItemsDirty(original, draft)).toBe(false);
  });

  it("detects description, number and count changes", () => {
    const original: LineItem[] = [{ description: "A", quantity: 1, unit_price: 2, amount: 2 }];
    expect(lineItemsDirty(original, [draftRow({ description: "B", quantity: "1", unit_price: "2", amount: "2" })])).toBe(true);
    expect(lineItemsDirty(original, [draftRow({ description: "A", quantity: "1", unit_price: "2", amount: "3" })])).toBe(true);
    expect(lineItemsDirty(original, [])).toBe(true);
  });
});

describe("lineItemMathMismatch", () => {
  it("uses a 0.02 tolerance", () => {
    expect(lineItemMathMismatch({ quantity: 3, unit_price: 10, amount: 30 })).toBeNull();
    expect(lineItemMathMismatch({ quantity: 3, unit_price: 10, amount: 30.02 })).toBeNull();
    expect(lineItemMathMismatch({ quantity: 3, unit_price: 10, amount: 30.03 })).toEqual({ product: 30, amount: 30.03 });
    expect(lineItemMathMismatch({ quantity: 2, unit_price: 0.1, amount: 0.2 })).toBeNull();
  });

  it("returns null when a value is missing or NaN", () => {
    expect(lineItemMathMismatch({ quantity: null, unit_price: 10, amount: 30 })).toBeNull();
    expect(lineItemMathMismatch({ quantity: 3, unit_price: 10, amount: null })).toBeNull();
    expect(lineItemMathMismatch({ quantity: Number.NaN, unit_price: 10, amount: 30 })).toBeNull();
  });
});

describe("evidence helpers", () => {
  const evidence: Record<string, EvidenceEntry[]> = {
    total: [
      { page: 1, bbox: [0.1, 0.8, 0.3, 0.85], snippet: "Total 1,080.00", source: "ocr" },
      { page: 2, bbox: [0.1, 0.2, 0.4, 0.3], snippet: "Total 1,080.00", source: "text_layer" },
    ],
    supplier_name: [{ source: "manual" } as unknown as EvidenceEntry],
    broken: [
      { page: 1, bbox: [0.5, 0.5, 0.2, 0.2], snippet: "reversed", source: "ocr" },
      { page: 1, bbox: [0.1, 0.1, 0.2], snippet: "short", source: "ocr" },
      { page: 1, bbox: ["0.1", 0.1, 0.2, 0.2] as unknown as number[], snippet: "strings", source: "ocr" },
      { page: 1, bbox: [0.1, 0.1, 0.2, 0.2], snippet: "good", source: "ocr" },
    ],
  };

  it("returns [] for missing or unknown keys", () => {
    expect(evidenceForField(evidence, "missing")).toEqual([]);
    expect(evidenceForField(evidence, null)).toEqual([]);
    expect(evidenceForField(null, "total")).toEqual([]);
  });

  it("finds pages and skips manual entries", () => {
    expect(firstEvidencePage(evidenceForField(evidence, "total"))).toBe(1);
    expect(firstEvidencePage(evidenceForField(evidence, "supplier_name"))).toBeNull();
    expect(evidencePage(evidence.total[1])).toBe(2);
    expect(evidencePage(evidence.supplier_name[0])).toBeNull();
  });

  it("normalizes and validates bboxes", () => {
    expect(evidenceBbox({ page: 1, bbox: [0.1, 0.2, 0.3, 0.4], snippet: "", source: "ocr" })).toEqual([0.1, 0.2, 0.3, 0.4]);
    expect(evidenceBbox({ page: 1, bbox: [0.5, 0.5, 0.2, 0.2], snippet: "", source: "ocr" })).toEqual([0.2, 0.2, 0.5, 0.5]);
    expect(evidenceBbox({ page: 1, bbox: [0.1, 0.1, 0.2], snippet: "", source: "ocr" })).toBeNull();
    expect(evidenceBbox({ page: 1, bbox: [0.5, 0.5, 0.5, 0.8], snippet: "", source: "ocr" })).toBeNull();
    expect(evidenceBbox({ source: "manual" } as unknown as EvidenceEntry)).toBeNull();
    expect(evidenceBbox({ page: 1, bbox: [0.1, 0.1, 0.2, 0.2], snippet: "" })).toEqual([0.1, 0.1, 0.2, 0.2]);
    expect(evidenceBbox({ page: 1, bbox: [-0.2, 0.1, 1.2, 0.5], snippet: "" })).toEqual([0, 0.1, 1, 0.5]);
  });

  it("collects boxes for a specific page only", () => {
    expect(evidenceBoxesForPage(evidence, "total", 1)).toHaveLength(1);
    expect(evidenceBoxesForPage(evidence, "total", 1)[0].bbox).toEqual([0.1, 0.8, 0.3, 0.85]);
    expect(evidenceBoxesForPage(evidence, "total", 2)).toHaveLength(1);
    expect(evidenceBoxesForPage(evidence, "total", 3)).toHaveLength(0);
    expect(evidenceBoxesForPage(evidence, "supplier_name", 1)).toHaveLength(0);
    const keys = evidenceForField(evidence, "broken").map(evidenceBbox);
    expect(keys.filter(Boolean)).toHaveLength(2);
  });
});

describe("records, findings and misc helpers", () => {
  it("clamps record indexes", () => {
    expect(clampRecordIndex("2", 3)).toBe(2);
    expect(clampRecordIndex("9", 3)).toBe(2);
    expect(clampRecordIndex("-4", 3)).toBe(0);
    expect(clampRecordIndex("abc", 3)).toBe(0);
    expect(clampRecordIndex(undefined, 3)).toBe(0);
    expect(clampRecordIndex(1.9, 3)).toBe(1);
    expect(clampRecordIndex(2, 0)).toBe(0);
    expect(clampRecordIndex(null, 1)).toBe(0);
  });

  it("labels record options", () => {
    const extraction = { data: baseData() } as Extraction;
    const record: RecordOut = { record_index: 0, extraction, findings: [] };
    expect(recordOptionLabel(record, 0)).toBe("Record 1 — Acme Supply Co");
    expect(
      recordOptionLabel(
        { record_index: 1, extraction: { data: baseData({ supplier_name: null, invoice_number: "INV-9" }) } as Extraction, findings: [] },
        1,
      ),
    ).toBe("Record 2 — INV-9");
    expect(recordOptionLabel({ record_index: 2, extraction: null, findings: [] }, 2)).toBe("Record 3 — no extraction");
    expect(recordOptionLabel(null, 0)).toBe("Record 1 — no extraction");
  });

  it("sorts findings by severity then id", () => {
    const make = (id: number, severity: string): Finding => ({
      id,
      rule_code: "X",
      severity,
      field: null,
      message: "",
      expected: null,
      actual: null,
      status: "open",
      record_index: 0,
      blocks_auto_approval: false,
      resolution_note: null,
      resolved_by: null,
      resolved_at: null,
      extraction_version: null,
      detail: null,
      created_at: null,
      updated_at: null,
    });
    const sorted = sortFindings([make(3, "info"), make(2, "warning"), make(1, "error"), make(4, "warning")]);
    expect(sorted.map((finding) => finding.id)).toEqual([1, 2, 4, 3]);
    expect(sortFindings(null)).toEqual([]);
  });

  it("humanizes event types", () => {
    expect(humanizeEventType("document.uploaded")).toBe("Document uploaded");
    expect(humanizeEventType("finding.resolved")).toBe("Finding resolved");
    expect(humanizeEventType("stage.extracting_text")).toBe("Stage extracting text");
    expect(humanizeEventType("manual_edit")).toBe("Manual edit");
    expect(humanizeEventType("")).toBe("Event");
    expect(humanizeEventType(null)).toBe("Event");
  });

  it("labels finding statuses", () => {
    expect(findingStatusLabel("open")).toBe("Open");
    expect(findingStatusLabel("resolved")).toBe("Resolved");
    expect(findingStatusLabel("ignored")).toBe("Ignored");
    expect(findingStatusLabel(null)).toBe("Open");
  });

  it("builds export filenames", () => {
    expect(exportFilename("Acme Supply Co", "invoice.pdf")).toBe("acme-supply-co.json");
    expect(exportFilename(null, "Invoice #1.pdf")).toBe("invoice-1-pdf.json");
    expect(exportFilename("", "")).toBe("document.json");
    expect(exportFilename("  ", "---")).toBe("document.json");
  });

  it("builds DOM ids from dotted field keys", () => {
    expect(fieldElementId("total")).toBe("detail-field-total");
    expect(fieldElementId("line_items.0.amount")).toBe("detail-field-line-items-0-amount");
  });

  it("compares drafts for raw dirty detection", () => {
    const original = baseData();
    const a = parseDraft(original);
    const b = parseDraft(original);
    expect(draftsEqual(a, b)).toBe(true);
    b.fields.total = "1080.0";
    expect(draftsEqual(a, b)).toBe(false);
    const c = parseDraft(original);
    c.lineItems.push(createDraftLineItem());
    expect(draftsEqual(a, c)).toBe(false);
  });

  it("finds the extraction for a record and builds the export payload", () => {
    const extraction = { version: 2, data: baseData() } as Extraction;
    const doc = {
      id: "doc-1",
      filename: "invoice.pdf",
      extraction,
      findings: [],
      records: [{ record_index: 0, extraction: null, findings: [] }, { record_index: 1, extraction, findings: [] }],
    } as unknown as DocumentDetail;
    expect(extractionForRecord(doc, 1)).toBe(extraction);
    expect(extractionForRecord(doc, 0)).toBe(extraction);
    const payload = buildExportPayload(doc, extraction, [], 1);
    expect(payload.record_index).toBe(1);
    expect(payload.extraction).toBe(extraction);
    expect(payload.document).not.toHaveProperty("extraction");
    expect(payload.document).not.toHaveProperty("findings");
    expect(payload.document).not.toHaveProperty("records");
    expect((payload.document as Record<string, unknown>).filename).toBe("invoice.pdf");
  });
});
