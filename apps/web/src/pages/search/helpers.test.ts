import { describe, expect, it } from "vitest";
import {
  DEFAULT_SEARCH_MODE,
  EMPTY_SEARCH_FILTERS,
  EXAMPLE_QUERIES,
  SEARCH_MODE_OPTIONS,
  activeFilterCount,
  breakdownEntries,
  buildSearchParams,
  filterChips,
  isUuid,
  parseSearchUrl,
  queryTerms,
  resultCountLabel,
  searchDurationLabel,
  serializeSearchUrl,
  type SearchUrlState,
} from "./helpers";

function stateWith(overrides: Partial<SearchUrlState> = {}): SearchUrlState {
  return {
    q: "office supplies",
    mode: "hybrid",
    rerank: false,
    filters: { ...EMPTY_SEARCH_FILTERS },
    ...overrides,
  };
}

describe("parseSearchUrl", () => {
  it("returns safe defaults for an empty URL", () => {
    const state = parseSearchUrl(new URLSearchParams());
    expect(state.q).toBe("");
    expect(state.mode).toBe("hybrid");
    expect(state.rerank).toBe(false);
    expect(state.filters).toEqual(EMPTY_SEARCH_FILTERS);
  });

  it("parses q, mode, rerank and every filter", () => {
    const params = new URLSearchParams({
      q: "  ACME invoice  ",
      mode: "keyword",
      rerank: "true",
      doc_type: "invoice",
      status: "completed",
      needs_review: "yes",
      supplier: "Acme",
      currency: "USD",
      has_findings: "no",
      validation_rule: "TOTAL_MISMATCH",
      invoice_date_from: "2026-01-01",
      invoice_date_to: "2026-03-31",
      total_min: "100",
      total_max: "500.5",
      batch_id: "123e4567-e89b-12d3-a456-426614174000",
      created_from: "2026-02-01",
      created_to: "2026-02-28",
    });
    const state = parseSearchUrl(params);
    expect(state.q).toBe("ACME invoice");
    expect(state.mode).toBe("keyword");
    expect(state.rerank).toBe(true);
    expect(state.filters.doc_type).toBe("invoice");
    expect(state.filters.status).toBe("completed");
    expect(state.filters.needs_review).toBe("yes");
    expect(state.filters.supplier).toBe("Acme");
    expect(state.filters.currency).toBe("USD");
    expect(state.filters.has_findings).toBe("no");
    expect(state.filters.validation_rule).toBe("TOTAL_MISMATCH");
    expect(state.filters.invoice_date_from).toBe("2026-01-01");
    expect(state.filters.invoice_date_to).toBe("2026-03-31");
    expect(state.filters.total_min).toBe("100");
    expect(state.filters.total_max).toBe("500.5");
    expect(state.filters.batch_id).toBe("123e4567-e89b-12d3-a456-426614174000");
    expect(state.filters.created_from).toBe("2026-02-01");
    expect(state.filters.created_to).toBe("2026-02-28");
  });

  it("falls back to hybrid for unknown modes and parses false booleans", () => {
    const params = new URLSearchParams({ mode: "fuzzy", rerank: "false", needs_review: "0" });
    const state = parseSearchUrl(params);
    expect(state.mode).toBe("hybrid");
    expect(state.rerank).toBe(false);
    expect(state.filters.needs_review).toBe("no");
  });
});

describe("serializeSearchUrl", () => {
  it("omits defaults and empty filters", () => {
    const serialized = serializeSearchUrl(stateWith({ q: "  invoice  " }));
    expect(serialized.toString()).toBe("q=invoice");
  });

  it("round-trips mode, rerank and filters", () => {
    const original = stateWith({
      q: "office supplies",
      mode: "semantic",
      rerank: true,
      filters: {
        ...EMPTY_SEARCH_FILTERS,
        doc_type: "invoice",
        needs_review: "yes",
        has_findings: "no",
        total_min: "50",
        batch_id: "123e4567-e89b-12d3-a456-426614174000",
        validation_rule: "TOTAL_MISMATCH",
      },
    });
    const serialized = serializeSearchUrl(original);
    expect(serialized.get("q")).toBe("office supplies");
    expect(serialized.get("mode")).toBe("semantic");
    expect(serialized.get("rerank")).toBe("true");
    expect(serialized.get("needs_review")).toBe("true");
    expect(serialized.get("has_findings")).toBe("false");
    expect(serialized.get("total_min")).toBe("50");
    const reparsed = parseSearchUrl(serialized);
    expect(reparsed).toEqual(original);
  });
});

describe("buildSearchParams", () => {
  it("builds only the non-empty filters and coerces totals", () => {
    const params = buildSearchParams(
      stateWith({
        mode: "keyword",
        rerank: true,
        filters: {
          ...EMPTY_SEARCH_FILTERS,
          status: "completed",
          needs_review: "no",
          has_findings: "yes",
          total_min: "10.5",
          total_max: "abc",
          supplier: "  Acme  ",
        },
      }),
    );
    expect(params).toEqual({
      q: "office supplies",
      mode: "keyword",
      rerank: true,
      status: "completed",
      needs_review: false,
      has_findings: true,
      supplier: "Acme",
      total_min: 10.5,
      total_max: "abc",
    });
  });

  it("adds cursor and limit when supplied", () => {
    const params = buildSearchParams(stateWith(), { cursor: "abc123", limit: 20 });
    expect(params.cursor).toBe("abc123");
    expect(params.limit).toBe(20);
  });

  it("omits optional values by default", () => {
    const params = buildSearchParams(stateWith());
    expect(params).toEqual({ q: "office supplies", mode: "hybrid", rerank: false });
    expect("cursor" in params).toBe(false);
  });
});

describe("isUuid", () => {
  it("accepts a standard UUID shape and rejects everything else", () => {
    expect(isUuid("123e4567-e89b-12d3-a456-426614174000")).toBe(true);
    expect(isUuid(" 123E4567-E89B-12D3-A456-426614174000 ")).toBe(true);
    expect(isUuid("not-a-uuid")).toBe(false);
    expect(isUuid("123e4567e89b12d3a456426614174000")).toBe(false);
    expect(isUuid("")).toBe(false);
    expect(isUuid(null)).toBe(false);
  });
});

describe("activeFilterCount / filterChips", () => {
  it("counts non-empty filters and labels chips", () => {
    const filters = {
      ...EMPTY_SEARCH_FILTERS,
      doc_type: "invoice",
      needs_review: "yes" as const,
      has_findings: "no" as const,
      validation_rule: "TOTAL_MISMATCH",
      invoice_date_from: "2026-03-01",
      batch_id: "123e4567-e89b-12d3-a456-426614174000",
    };
    expect(activeFilterCount(filters)).toBe(6);
    const chips = filterChips(filters);
    expect(chips.map((chip) => `${chip.label}: ${chip.value}`)).toEqual([
      "Type: Invoice",
      "Needs review: Yes",
      "Findings: Without open findings",
      "Rule: Total doesn't add up",
      "Invoice from: 1 Mar 2026",
      "Batch: 123e4567-e89b-12d3-a456-426614174000",
    ]);
  });

  it("returns no chips and zero count for empty filters", () => {
    expect(activeFilterCount(EMPTY_SEARCH_FILTERS)).toBe(0);
    expect(filterChips(EMPTY_SEARCH_FILTERS)).toEqual([]);
  });
});

describe("breakdownEntries", () => {
  it("keeps only non-null signals in order, with tooltips and fixed decimals", () => {
    const entries = breakdownEntries({
      bm25: 12.34567,
      vector: null,
      rrf: 0.0321,
      rerank: 0.84321,
    });
    expect(entries.map((entry) => entry.key)).toEqual(["bm25", "rrf", "rerank"]);
    expect(entries.map((entry) => entry.label)).toEqual([
      "Keyword score",
      "Combined score",
      "Rerank score",
    ]);
    expect(entries.map((entry) => entry.display)).toEqual(["12.3457", "0.0321", "0.8432"]);
    expect(entries.map((entry) => entry.title)).toEqual([
      "Keyword score (BM25)",
      "Combined score (reciprocal rank fusion, RRF)",
      "Rerank score (cross-encoder)",
    ]);
  });

  it("handles missing breakdowns", () => {
    expect(breakdownEntries(null)).toEqual([]);
    expect(breakdownEntries({ bm25: null, vector: null, rrf: null, rerank: null })).toEqual([]);
  });
});

describe("queryTerms", () => {
  it("splits, strips punctuation, dedupes and drops single letters when longer terms exist", () => {
    expect(queryTerms('"office supplies", a office  invoice')).toEqual([
      "office",
      "supplies",
      "invoice",
    ]);
  });

  it("keeps single-letter terms when nothing longer exists", () => {
    expect(queryTerms("a")).toEqual(["a"]);
    expect(queryTerms("   ")).toEqual([]);
  });
});

describe("mode options and example queries", () => {
  it("exposes the three modes with hybrid as default", () => {
    expect(DEFAULT_SEARCH_MODE).toBe("hybrid");
    expect(SEARCH_MODE_OPTIONS.map((option) => option.value)).toEqual([
      "keyword",
      "semantic",
      "hybrid",
    ]);
    expect(SEARCH_MODE_OPTIONS.map((option) => option.testId)).toEqual([
      "search-mode-keyword",
      "search-mode-semantic",
      "search-mode-hybrid",
    ]);
    expect(EXAMPLE_QUERIES.length).toBeGreaterThan(1);
  });
});

describe("resultCountLabel", () => {
  it("singularizes one result and groups larger counts", () => {
    expect(resultCountLabel(1)).toBe("1 result");
    expect(resultCountLabel(14)).toBe("14 results");
    expect(resultCountLabel(1200)).toBe("1,200 results");
  });
});

describe("searchDurationLabel", () => {
  it("uses a readable sub-millisecond floor and defers to the formatter", () => {
    expect(searchDurationLabel(0)).toBe("<1 ms");
    expect(searchDurationLabel(0.4)).toBe("<1 ms");
    expect(searchDurationLabel(1)).toBe("1 ms");
    expect(searchDurationLabel(182.4)).toBe("182 ms");
    expect(searchDurationLabel(1200)).toBe("1.2 s");
    expect(searchDurationLabel(null)).toBe("—");
    expect(searchDurationLabel(-1)).toBe("—");
  });
});

describe("breakdownEntries vector chip", () => {
  it("labels vector similarity as Meaning score", () => {
    const entries = breakdownEntries({ bm25: null, vector: 0.91234, rrf: null, rerank: null });
    expect(entries).toEqual([
      {
        key: "vector",
        label: "Meaning score",
        title: "Meaning score (vector similarity)",
        value: 0.91234,
        display: "0.9123",
      },
    ]);
  });
});
