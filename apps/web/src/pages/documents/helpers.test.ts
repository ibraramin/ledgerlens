import { describe, expect, it } from "vitest";
import {
  DEFAULT_DOCUMENTS_QUERY,
  activeFilterChips,
  ariaSortFor,
  clearAllFilters,
  clearFilter,
  computeVirtualWindow,
  countActiveFilters,
  defaultOrderForSort,
  documentRowIdentity,
  describeRange,
  documentReviewReason,
  parseDocumentsSearchParams,
  pageCountText,
  toApiParams,
  toExportBody,
  toSearchParams,
  toggleSort,
  updateFilters,
  updatePaging,
} from "./helpers";

describe("parseDocumentsSearchParams", () => {
  it("returns defaults for an empty query string", () => {
    expect(parseDocumentsSearchParams("")).toEqual(DEFAULT_DOCUMENTS_QUERY);
  });

  it("accepts deep links from the dashboard", () => {
    const state = parseDocumentsSearchParams("?needs_review=true");
    expect(state.needs_review).toBe("true");
    expect(parseDocumentsSearchParams("?has_findings=true").has_findings).toBe("true");
    expect(parseDocumentsSearchParams("?status=failed").status).toBe("failed");
  });

  it("parses every filter, sort and paging param", () => {
    const search = new URLSearchParams({
      status: "completed",
      doc_type: "spreadsheet_invoice",
      needs_review: "false",
      supplier: "  Acme Ltd  ",
      currency: "usd",
      has_findings: "false",
      validation_rule: "TOTAL_MISMATCH",
      invoice_date_from: "2026-03-01",
      invoice_date_to: "2026-03-31",
      total_min: "100.50",
      total_max: "900",
      created_from: "2026-02-01",
      created_to: "2026-02-28",
      batch_id: " batch-1 ",
      sort: "total",
      order: "asc",
      limit: "50",
      offset: "100",
    });
    const state = parseDocumentsSearchParams(search);
    expect(state).toEqual({
      status: "completed",
      doc_type: "spreadsheet_invoice",
      needs_review: "false",
      supplier: "Acme Ltd",
      currency: "usd",
      has_findings: "false",
      validation_rule: "TOTAL_MISMATCH",
      invoice_date_from: "2026-03-01",
      invoice_date_to: "2026-03-31",
      total_min: "100.50",
      total_max: "900",
      created_from: "2026-02-01",
      created_to: "2026-02-28",
      batch_id: "batch-1",
      sort: "total",
      order: "asc",
      limit: 50,
      offset: 100,
    });
  });

  it("drops invalid enum, date, amount and paging values", () => {
    const search =
      "?status=done&doc_type=pdf&needs_review=maybe&has_findings=1&validation_rule=NOPE" +
      "&invoice_date_from=2026-3-1&total_min=abc&created_to=yesterday&sort=owner&order=up" +
      "&limit=33&offset=-5";
    const state = parseDocumentsSearchParams(search);
    expect(state.status).toBe("");
    expect(state.doc_type).toBe("");
    expect(state.needs_review).toBe("");
    expect(state.has_findings).toBe("");
    expect(state.validation_rule).toBe("");
    expect(state.invoice_date_from).toBe("");
    expect(state.total_min).toBe("");
    expect(state.created_to).toBe("");
    expect(state.sort).toBe("created_at");
    expect(state.order).toBe("desc");
    expect(state.limit).toBe(25);
    expect(state.offset).toBe(0);
  });

  it("accepts a literal 'all' as cleared", () => {
    const state = parseDocumentsSearchParams("?status=all&doc_type=all");
    expect(state.status).toBe("");
    expect(state.doc_type).toBe("");
  });
});

describe("toSearchParams", () => {
  it("omits defaults and round-trips active values", () => {
    expect(toSearchParams(DEFAULT_DOCUMENTS_QUERY).toString()).toBe("");
    const state = {
      ...DEFAULT_DOCUMENTS_QUERY,
      status: "failed",
      needs_review: "true" as const,
      supplier: "Acme",
      sort: "total" as const,
      order: "asc" as const,
      limit: 100,
      offset: 50,
    };
    const params = toSearchParams(state);
    expect(params.get("status")).toBe("failed");
    expect(params.get("needs_review")).toBe("true");
    expect(params.get("supplier")).toBe("Acme");
    expect(params.get("sort")).toBe("total");
    expect(params.get("order")).toBe("asc");
    expect(params.get("limit")).toBe("100");
    expect(params.get("offset")).toBe("50");
    expect(parseDocumentsSearchParams(params)).toEqual(state);
  });
});

describe("toApiParams", () => {
  it("always sends sort, order, limit and offset", () => {
    expect(toApiParams(DEFAULT_DOCUMENTS_QUERY)).toEqual({
      sort: "created_at",
      order: "desc",
      limit: 25,
      offset: 0,
    });
  });

  it("omits empty filters and converts tri-state booleans + amounts", () => {
    const state = {
      ...DEFAULT_DOCUMENTS_QUERY,
      status: "completed",
      needs_review: "true" as const,
      has_findings: "false" as const,
      supplier: "  Acme  ",
      currency: "usd",
      validation_rule: "TOTAL_MISMATCH",
      invoice_date_from: "2026-03-01",
      total_min: "10.5",
      total_max: "",
      batch_id: "b-1",
      offset: 25,
    };
    expect(toApiParams(state)).toEqual({
      status: "completed",
      needs_review: true,
      has_findings: false,
      supplier: "Acme",
      currency: "USD",
      validation_rule: "TOTAL_MISMATCH",
      invoice_date_from: "2026-03-01",
      total_min: "10.5",
      batch_id: "b-1",
      sort: "created_at",
      order: "desc",
      limit: 25,
      offset: 25,
    });
  });

  it("does not send non-numeric amount text", () => {
    const state = { ...DEFAULT_DOCUMENTS_QUERY, total_min: "abc", total_max: "50" };
    const params = toApiParams(state);
    expect(params.total_min).toBeUndefined();
    expect(params.total_max).toBe("50");
  });
});

describe("toExportBody", () => {
  it("includes the format and active filters only", () => {
    expect(toExportBody(DEFAULT_DOCUMENTS_QUERY, "csv")).toEqual({ format: "csv" });
    const state = {
      ...DEFAULT_DOCUMENTS_QUERY,
      needs_review: "true" as const,
      has_findings: "true" as const,
      supplier: "Acme",
      currency: "eur",
      validation_rule: "TOTAL_MISMATCH",
      batch_id: "b1",
      total_max: "500",
      sort: "total" as const,
      offset: 25,
    };
    expect(toExportBody(state, "xlsx")).toEqual({
      format: "xlsx",
      needs_review: true,
      has_findings: true,
      supplier: "Acme",
      currency: "EUR",
      validation_rule: "TOTAL_MISMATCH",
      batch_id: "b1",
      total_max: "500",
    });
  });
});

describe("filter counts and chips", () => {
  it("counts only active filter fields, not sort or paging", () => {
    const state = {
      ...DEFAULT_DOCUMENTS_QUERY,
      status: "failed",
      needs_review: "false" as const,
      supplier: " ",
      currency: "USD",
      sort: "total" as const,
      order: "asc" as const,
      limit: 100,
      offset: 50,
    };
    expect(countActiveFilters(state)).toBe(3);
    expect(countActiveFilters(DEFAULT_DOCUMENTS_QUERY)).toBe(0);
  });

  it("builds human-readable chips with labels and formatted dates", () => {
    const chips = activeFilterChips({
      ...DEFAULT_DOCUMENTS_QUERY,
      status: "completed",
      doc_type: "receipt",
      needs_review: "true",
      has_findings: "false",
      supplier: "Acme",
      currency: "usd",
      validation_rule: "TOTAL_MISMATCH",
      invoice_date_from: "2026-03-27",
      total_min: "10",
      batch_id: "abc",
    });
    expect(chips).toEqual([
      { key: "status", label: "Status", value: "Completed" },
      { key: "doc_type", label: "Type", value: "Receipt" },
      { key: "needs_review", label: "Needs review", value: "Yes" },
      { key: "has_findings", label: "Open findings", value: "No" },
      { key: "supplier", label: "Supplier", value: "Acme" },
      { key: "currency", label: "Currency", value: "USD" },
      { key: "validation_rule", label: "Rule", value: "Total doesn't add up" },
      { key: "invoice_date_from", label: "Invoice date from", value: "27 Mar 2026" },
      { key: "total_min", label: "Total min", value: "10" },
      { key: "batch_id", label: "Batch", value: "abc" },
    ]);
  });
});

describe("filter and paging mutations", () => {
  it("updateFilters sets values and resets offset", () => {
    const state = { ...DEFAULT_DOCUMENTS_QUERY, offset: 50 };
    const next = updateFilters(state, { status: "failed", supplier: "Acme" });
    expect(next.status).toBe("failed");
    expect(next.supplier).toBe("Acme");
    expect(next.offset).toBe(0);
  });

  it("updatePaging defaults offset to 0 unless given", () => {
    const state = { ...DEFAULT_DOCUMENTS_QUERY, offset: 50, limit: 50 };
    expect(updatePaging(state, { limit: 100 }).offset).toBe(0);
    expect(updatePaging(state, { offset: 100 }).offset).toBe(100);
    expect(updatePaging(state, { offset: -10 }).offset).toBe(0);
  });

  it("clearAllFilters resets filters but keeps sort and page size", () => {
    const state = {
      ...DEFAULT_DOCUMENTS_QUERY,
      status: "failed",
      supplier: "Acme",
      needs_review: "true" as const,
      sort: "total" as const,
      order: "asc" as const,
      limit: 100,
      offset: 50,
    };
    const cleared = clearAllFilters(state);
    expect(cleared.status).toBe("");
    expect(cleared.supplier).toBe("");
    expect(cleared.needs_review).toBe("");
    expect(cleared.sort).toBe("total");
    expect(cleared.order).toBe("asc");
    expect(cleared.limit).toBe(100);
    expect(cleared.offset).toBe(0);
  });

  it("clearFilter removes one field and resets offset", () => {
    const state = {
      ...DEFAULT_DOCUMENTS_QUERY,
      status: "failed",
      supplier: "Acme",
      offset: 25,
    };
    const next = clearFilter(state, "supplier");
    expect(next.supplier).toBe("");
    expect(next.status).toBe("failed");
    expect(next.offset).toBe(0);
  });
});

describe("sorting", () => {
  it("picks natural default directions", () => {
    expect(defaultOrderForSort("supplier_name")).toBe("asc");
    expect(defaultOrderForSort("filename")).toBe("asc");
    expect(defaultOrderForSort("status")).toBe("asc");
    expect(defaultOrderForSort("created_at")).toBe("desc");
    expect(defaultOrderForSort("total")).toBe("desc");
    expect(defaultOrderForSort("invoice_date")).toBe("desc");
  });

  it("toggles the active column and switches columns with a default order", () => {
    const state = { ...DEFAULT_DOCUMENTS_QUERY, offset: 25 };
    const bySupplier = toggleSort(state, "supplier_name");
    expect(bySupplier.sort).toBe("supplier_name");
    expect(bySupplier.order).toBe("asc");
    expect(bySupplier.offset).toBe(0);

    const flipped = toggleSort(bySupplier, "supplier_name");
    expect(flipped.order).toBe("desc");

    const byTotal = toggleSort(flipped, "total");
    expect(byTotal.sort).toBe("total");
    expect(byTotal.order).toBe("desc");

    expect(toggleSort(byTotal, "total").order).toBe("asc");
  });

  it("maps aria-sort values", () => {
    const base = { ...DEFAULT_DOCUMENTS_QUERY, sort: "total" as const, order: "desc" as const };
    expect(ariaSortFor(base, "total")).toBe("descending");
    expect(ariaSortFor({ ...base, order: "asc" }, "total")).toBe("ascending");
    expect(ariaSortFor(base, "created_at")).toBe("none");
  });
});

describe("display helpers", () => {
  it("describes the visible range", () => {
    expect(describeRange(0, 25, 132)).toEqual({ from: 1, to: 25 });
    expect(describeRange(25, 25, 132)).toEqual({ from: 26, to: 50 });
    expect(describeRange(125, 7, 132)).toEqual({ from: 126, to: 132 });
    expect(describeRange(0, 0, 0)).toEqual({ from: 0, to: 0 });
    expect(describeRange(25, 0, 10)).toEqual({ from: 0, to: 0 });
  });

  it("formats page/sheet counts", () => {
    expect(pageCountText({ page_count: 3, sheet_count: null })).toBe("3");
    expect(pageCountText({ page_count: null, sheet_count: 2 })).toBe("2");
    expect(pageCountText({ page_count: null, sheet_count: null })).toBe("—");
  });

  it("derives the review reason", () => {
    expect(
      documentReviewReason({ is_near_duplicate: true, needs_review: true, review_status: "pending" }),
    ).toBe("Possible duplicate");
    expect(
      documentReviewReason({ is_near_duplicate: false, needs_review: true, review_status: "pending" }),
    ).toBe("Needs review");
    expect(
      documentReviewReason({ is_near_duplicate: false, needs_review: false, review_status: "approved" }),
    ).toBe("Approved");
  });

  it("re-exports computeVirtualWindow", () => {
    expect(
      computeVirtualWindow({ count: 40, rowHeight: 56, viewportHeight: 560, scrollTop: 0 }).end,
    ).toBeGreaterThan(0);
  });
});

describe("documentRowIdentity", () => {
  it("leads with supplier and lists invoice number then filename", () => {
    expect(
      documentRowIdentity({
        supplier_name: "  Acme Supplies ",
        invoice_number: " INV-1042 ",
        filename: "invoice-1042.pdf",
        original_filename: "invoice-1042.pdf",
      }),
    ).toEqual({
      primary: "Acme Supplies",
      secondary: "INV-1042 · invoice-1042.pdf",
      invoiceNumber: "INV-1042",
      filename: "invoice-1042.pdf",
    });
  });

  it("falls back to filename without repeating it when supplier is missing", () => {
    expect(
      documentRowIdentity({
        supplier_name: null,
        invoice_number: "INV-9",
        filename: "scan.pdf",
        original_filename: "scan.pdf",
      }),
    ).toEqual({
      primary: "scan.pdf",
      secondary: "INV-9",
      invoiceNumber: "INV-9",
      filename: "scan.pdf",
    });
    expect(
      documentRowIdentity({
        supplier_name: "   ",
        invoice_number: null,
        filename: "scan.pdf",
        original_filename: "scan.pdf",
      }),
    ).toEqual({
      primary: "scan.pdf",
      secondary: null,
      invoiceNumber: null,
      filename: "scan.pdf",
    });
  });

  it("uses original_filename and a final label rather than an em dash", () => {
    expect(
      documentRowIdentity({
        supplier_name: "",
        invoice_number: "",
        filename: "",
        original_filename: "original.pdf",
      }),
    ).toEqual({
      primary: "original.pdf",
      secondary: null,
      invoiceNumber: null,
      filename: "original.pdf",
    });
    expect(
      documentRowIdentity({
        supplier_name: null,
        invoice_number: null,
        filename: "",
        original_filename: "",
      }),
    ).toMatchObject({ primary: "Untitled document", secondary: null });
  });
});
