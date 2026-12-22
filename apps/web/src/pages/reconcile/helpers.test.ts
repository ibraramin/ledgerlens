import { describe, expect, it } from "vitest";
import type {
  DocumentSummary,
  ReconciliationFieldResult,
  ReconciliationLineItemPair,
  ReconciliationLineItemResults,
} from "../../types";
import {
  autoReconcileToastTitle,
  describeUnmatchedLine,
  differenceLines,
  displayValue,
  docDisplayName,
  docOptionLabel,
  formatReconciliationStatus,
  humanizeMethod,
  isUuid,
  normalizeReconcileStatusFilter,
  orderFieldResults,
  orderLinePairs,
  parseRecordIndex,
  shortId,
  summarizeFieldResults,
  summarizeLineItems,
} from "./helpers";

function fieldResult(
  field: string,
  status: "match" | "mismatch" = "match",
): ReconciliationFieldResult {
  return {
    field,
    source_value: "1",
    target_value: "1",
    status,
    method: status === "match" ? "exact" : "tolerance",
  };
}

function linePair(
  source: number,
  target: number,
  status: "match" | "mismatch",
  differences: ReconciliationLineItemPair["differences"] = [],
): ReconciliationLineItemPair {
  return {
    source_line_no: source,
    target_line_no: target,
    status,
    description_similarity: 1,
    differences,
  };
}

const baseDoc: Pick<DocumentSummary, "supplier_name" | "invoice_number" | "filename"> = {
  supplier_name: "Acme Supplies",
  invoice_number: "INV-1042",
  filename: "invoice-1042.pdf",
};

describe("formatReconciliationStatus", () => {
  it("maps statuses to labels and tones", () => {
    expect(formatReconciliationStatus("matched")).toEqual({ label: "Matched", tone: "success" });
    expect(formatReconciliationStatus("partial")).toEqual({
      label: "Partial match",
      tone: "warning",
    });
    expect(formatReconciliationStatus("mismatched")).toEqual({
      label: "Mismatched",
      tone: "danger",
    });
    expect(formatReconciliationStatus("error")).toEqual({
      label: "Couldn't compare",
      tone: "danger",
    });
    expect(formatReconciliationStatus("weird")).toEqual({ label: "Weird", tone: "neutral" });
    expect(formatReconciliationStatus(null)).toEqual({ label: "—", tone: "neutral" });
  });
});

describe("humanizeMethod", () => {
  it("maps every backend method to match wording", () => {
    expect(humanizeMethod("exact")).toBe("Identical");
    expect(humanizeMethod("tolerance")).toBe("Within tolerance");
    expect(humanizeMethod("normalized")).toBe("Normalized match");
    expect(humanizeMethod("fuzzy")).toBe("Fuzzy match");
    expect(humanizeMethod("both_missing")).toBe("Both empty");
    expect(humanizeMethod("missing")).toBe("Missing on one side");
    expect(humanizeMethod("exact", "match")).toBe("Identical");
    expect(humanizeMethod("CUSTOM_RULE")).toBe("Custom rule");
    expect(humanizeMethod(null)).toBe("—");
  });

  it("describes the outcome on mismatch rows instead of match wording", () => {
    expect(humanizeMethod("exact", "mismatch")).toBe("Values differ");
    expect(humanizeMethod("tolerance", "mismatch")).toBe("Outside tolerance");
    expect(humanizeMethod("normalized", "mismatch")).toBe("Different after normalization");
    expect(humanizeMethod("fuzzy", "mismatch")).toBe("Not similar");
    expect(humanizeMethod("missing", "mismatch")).toBe("Missing on one side");
    expect(humanizeMethod("both_missing", "mismatch")).toBe("Both empty");
    expect(humanizeMethod("CUSTOM_RULE", "mismatch")).toBe("Custom rule");
    expect(humanizeMethod("exact", " MISMATCH ")).toBe("Values differ");
  });
});

describe("displayValue / differenceLines", () => {
  it("renders missing values as an em dash", () => {
    expect(displayValue(null)).toBe("—");
    expect(displayValue("  ")).toBe("—");
    expect(displayValue("Acme")).toBe("Acme");
  });

  it("builds readable sentences and trims redundant 4-decimal zeros", () => {
    const lines = differenceLines({
      differences: [
        { field: "quantity", source_value: "2.0000", target_value: "3.0000" },
        { field: "amount", source_value: "12.00", target_value: null },
        { field: "description", source_value: "Office supplies", target_value: "Office supply" },
      ],
    });
    expect(lines).toEqual([
      "Qty: 2 → 3",
      "Line total: 12.00 → —",
      "Description: Office supplies → Office supply",
    ]);
  });

  it("returns an empty list when a pair has no differences", () => {
    expect(differenceLines({ differences: [] })).toEqual([]);
  });
});

describe("ordering and summaries", () => {
  it("puts mismatches before matches while keeping relative order", () => {
    const ordered = orderFieldResults([
      fieldResult("supplier_name", "match"),
      fieldResult("total", "mismatch"),
      fieldResult("invoice_date", "match"),
      fieldResult("tax", "mismatch"),
    ]);
    expect(ordered.map((row) => row.field)).toEqual([
      "total",
      "tax",
      "supplier_name",
      "invoice_date",
    ]);
    expect(summarizeFieldResults(ordered)).toEqual({ matched: 2, total: 4 });
  });

  it("puts mismatched line pairs first", () => {
    const ordered = orderLinePairs([
      linePair(1, 1, "match"),
      linePair(2, 2, "mismatch"),
      linePair(3, 3, "match"),
    ]);
    expect(ordered.map((pair) => pair.source_line_no)).toEqual([2, 1, 3]);
  });

  it("summarizes line item results with safe fallbacks", () => {
    const results: ReconciliationLineItemResults = {
      source_count: 3,
      target_count: 4,
      matched_count: 1,
      mismatched_count: 1,
      pairs: [linePair(1, 1, "match"), linePair(2, 2, "mismatch")],
      unmatched_source: [{ line_no: 3, description: "Paper", amount: "10.00" }],
      unmatched_target: [
        { line_no: 3, description: "Pens", amount: "5.00" },
        { line_no: 4, description: "Ink", amount: "8.00" },
      ],
    };
    const summary = summarizeLineItems(results);
    expect(summary).toMatchObject({
      sourceCount: 3,
      targetCount: 4,
      matchedCount: 1,
      mismatchedCount: 1,
      unmatchedSourceCount: 1,
      unmatchedTargetCount: 2,
      hasAny: true,
    });

    const empty = summarizeLineItems({});
    expect(empty).toMatchObject({
      sourceCount: 0,
      targetCount: 0,
      matchedCount: 0,
      mismatchedCount: 0,
      hasAny: false,
    });
    expect(summarizeLineItems(null).hasAny).toBe(false);
  });
});

describe("document identity", () => {
  it("leads with supplier and invoice number, then filename, then short id", () => {
    expect(docDisplayName(baseDoc)).toBe("Acme Supplies · INV-1042");
    expect(docDisplayName({ ...baseDoc, invoice_number: null })).toBe("Acme Supplies");
    expect(
      docDisplayName({ supplier_name: null, invoice_number: null, filename: "scan.pdf" }),
    ).toBe("scan.pdf");
    expect(
      docDisplayName(
        { supplier_name: null, invoice_number: null, filename: "" },
        "123e4567-e89b-12d3-a456-426614174000",
      ),
    ).toBe("123e4567");
    expect(docDisplayName(null)).toBe("Unknown document");
  });

  it("formats picker option labels", () => {
    expect(docOptionLabel({ ...baseDoc, id: "123e4567-e89b-12d3-a456-426614174000" })).toBe(
      "Acme Supplies · INV-1042 — invoice-1042.pdf",
    );
    expect(
      docOptionLabel({
        id: "123e4567-e89b-12d3-a456-426614174000",
        supplier_name: null,
        invoice_number: null,
        filename: "scan.pdf",
      }),
    ).toBe("scan.pdf");
    expect(
      docOptionLabel({
        id: "123e4567-e89b-12d3-a456-426614174000",
        supplier_name: null,
        invoice_number: null,
        filename: "",
      }),
    ).toBe("123e4567");
  });
});

describe("describeUnmatchedLine", () => {
  it("describes line number, description and formatted amounts", () => {
    expect(
      describeUnmatchedLine({
        line_no: 4,
        description: "  Office supplies ",
        quantity: "2.0000",
        unit_price: "5.5000",
        tax_rate: "20.0000",
        amount: "11.00",
      }),
    ).toEqual({
      lineNo: "Line 4",
      description: "Office supplies",
      details: ["Qty 2", "Unit price 5.5", "Tax rate 20", "Line total 11.00"],
    });
  });

  it("falls back when line number and description are missing", () => {
    expect(describeUnmatchedLine({})).toEqual({
      lineNo: "Line",
      description: "No description",
      details: [],
    });
  });
});

describe("parseRecordIndex", () => {
  it("accepts non-negative integers only", () => {
    expect(parseRecordIndex("0")).toBe(0);
    expect(parseRecordIndex(" 2 ")).toBe(2);
    expect(parseRecordIndex("")).toBeNull();
    expect(parseRecordIndex("-1")).toBeNull();
    expect(parseRecordIndex("1.5")).toBeNull();
    expect(parseRecordIndex("abc")).toBeNull();
  });
});

describe("misc helpers", () => {
  it("shortens ids safely", () => {
    expect(shortId("123e4567-e89b-12d3-a456-426614174000")).toBe("123e4567");
    expect(shortId("")).toBe("—");
    expect(shortId(null)).toBe("—");
  });

  it("normalizes the status filter", () => {
    expect(normalizeReconcileStatusFilter("MATCHED")).toBe("matched");
    expect(normalizeReconcileStatusFilter("error")).toBe("error");
    expect(normalizeReconcileStatusFilter("bogus")).toBe("");
    expect(normalizeReconcileStatusFilter(null)).toBe("");
  });

  it("validates the optional batch UUID shape", () => {
    expect(isUuid("123e4567-e89b-12d3-a456-426614174000")).toBe(true);
    expect(isUuid("not-a-uuid")).toBe(false);
    expect(isUuid("")).toBe(false);
  });

  it("writes the auto-match toast title", () => {
    expect(autoReconcileToastTitle(0)).toBe("No new matches found");
    expect(autoReconcileToastTitle(3)).toBe("+3 reconciliation(s) created");
  });
});
