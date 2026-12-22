import { describe, expect, it } from "vitest";
import {
  fmtBytes,
  fmtCompactNumber,
  fmtDate,
  fmtDateLong,
  fmtDateTime,
  fmtDurationMs,
  fmtMoney,
  fmtNumber,
  fmtPercent,
  fmtTimeAgo,
  formatIsoDate,
  pluralize,
  splitHighlight,
} from "./format";

describe("fmtMoney", () => {
  it("formats with the ISO code appended by default", () => {
    expect(fmtMoney(1234.5, "USD")).toBe("1,234.50 USD");
    expect(fmtMoney(0, "eur")).toBe("0.00 EUR");
    expect(fmtMoney(-12.3, "GBP")).toBe("-12.30 GBP");
  });

  it("falls back to a plain amount when currency is missing", () => {
    expect(fmtMoney(1234.5, null)).toBe("1,234.50");
    expect(fmtMoney(1000000, "USD")).toBe("1,000,000.00 USD");
  });

  it("returns an em dash for null/undefined/NaN", () => {
    expect(fmtMoney(null, "USD")).toBe("—");
    expect(fmtMoney(undefined)).toBe("—");
    expect(fmtMoney(Number.NaN, "USD")).toBe("—");
  });

  it("supports symbol display and custom decimals", () => {
    const withSymbol = fmtMoney(1234.5, "USD", { showCode: false, symbol: true });
    expect(withSymbol).toContain("1,234.50");
    expect(fmtMoney(10, "USD", { maximumFractionDigits: 0, minimumFractionDigits: 0 })).toBe(
      "10 USD",
    );
  });
});

describe("fmtNumber / fmtCompactNumber", () => {
  it("formats numbers and handles null", () => {
    expect(fmtNumber(1234.567)).toBe("1,234.567");
    expect(fmtNumber(2, 0)).toBe("2");
    expect(fmtNumber(1234.5, 2)).toBe("1,234.50");
    expect(fmtNumber(null)).toBe("—");
  });

  it("formats compact numbers", () => {
    expect(fmtCompactNumber(1234)).toBe("1.2K");
    expect(fmtCompactNumber(null)).toBe("—");
  });
});

describe("dates", () => {
  it("formats date-only strings without timezone shifting", () => {
    expect(fmtDate("2026-03-27")).toBe("27 Mar 2026");
    expect(fmtDate("2026-01-01")).toBe("1 Jan 2026");
    expect(fmtDate("2026-12-31")).toBe("31 Dec 2026");
  });

  it("handles null and invalid input", () => {
    expect(fmtDate(null)).toBe("—");
    expect(fmtDate(undefined)).toBe("—");
    expect(fmtDate("not-a-date")).toBe("not-a-date");
  });

  it("formats long dates", () => {
    expect(fmtDateLong("2026-03-27")).toBe("27 March 2026");
    expect(fmtDateLong(null)).toBe("—");
  });

  it("formats local datetimes", () => {
    expect(fmtDateTime("2026-03-27T14:05:00")).toBe("27 Mar 2026, 14:05");
    expect(fmtDateTime("2026-03-27T09:07:00")).toBe("27 Mar 2026, 09:07");
    expect(fmtDateTime(null)).toBe("—");
  });

  it("produces ISO dates for date inputs", () => {
    expect(formatIsoDate("2026-03-27")).toBe("2026-03-27");
    expect(formatIsoDate("2026-03-27T14:05:00")).toBe("2026-03-27");
    expect(formatIsoDate(new Date(2026, 2, 27))).toBe("2026-03-27");
    expect(formatIsoDate(null)).toBe("");
    expect(formatIsoDate("")).toBe("");
  });

  it("formats relative time", () => {
    const now = Date.parse("2026-03-27T12:00:00Z");
    expect(fmtTimeAgo("2026-03-27T11:59:50Z", now)).toBe("just now");
    expect(fmtTimeAgo("2026-03-27T11:55:00Z", now)).toBe("5 min ago");
    expect(fmtTimeAgo("2026-03-27T09:00:00Z", now)).toBe("3 h ago");
    expect(fmtTimeAgo("2026-03-25T12:00:00Z", now)).toBe("2 d ago");
    expect(fmtTimeAgo(null, now)).toBe("—");
  });
});

describe("fmtBytes / fmtPercent / fmtDurationMs", () => {
  it("formats bytes", () => {
    expect(fmtBytes(0)).toBe("0 B");
    expect(fmtBytes(512)).toBe("512 B");
    expect(fmtBytes(1024)).toBe("1.0 KB");
    expect(fmtBytes(1536)).toBe("1.5 KB");
    expect(fmtBytes(15 * 1024)).toBe("15 KB");
    expect(fmtBytes(1024 * 1024 * 2.5)).toBe("2.5 MB");
    expect(fmtBytes(null)).toBe("—");
  });

  it("formats percent fractions", () => {
    expect(fmtPercent(0.92)).toBe("92%");
    expect(fmtPercent(0.616, 1)).toBe("61.6%");
    expect(fmtPercent(1)).toBe("100%");
    expect(fmtPercent(null)).toBe("—");
  });

  it("formats durations", () => {
    expect(fmtDurationMs(212)).toBe("212 ms");
    expect(fmtDurationMs(999)).toBe("999 ms");
    expect(fmtDurationMs(1234)).toBe("1.2 s");
    expect(fmtDurationMs(60000)).toBe("1m 00s");
    expect(fmtDurationMs(65000)).toBe("1m 05s");
    expect(fmtDurationMs(125000)).toBe("2m 05s");
    expect(fmtDurationMs(null)).toBe("—");
  });
});

describe("pluralize", () => {
  it("uses singular/plural forms", () => {
    expect(pluralize(1, "invoice")).toBe("1 invoice");
    expect(pluralize(2, "invoice")).toBe("2 invoices");
    expect(pluralize(0, "invoice")).toBe("0 invoices");
    expect(pluralize(1, "match", "matches")).toBe("1 match");
    expect(pluralize(3, "match", "matches")).toBe("3 matches");
    expect(pluralize(1200, "invoice")).toBe("1,200 invoices");
  });
});

describe("splitHighlight", () => {
  it("marks case-insensitive term matches", () => {
    expect(splitHighlight("ACME invoice 2026", ["acme"])).toEqual([
      { text: "ACME", match: true },
      { text: " invoice 2026", match: false },
    ]);
  });

  it("handles multiple terms and regex characters", () => {
    const parts = splitHighlight("INV-1042 total $1,200.00", ["inv-1042", "1,200.00"]);
    expect(parts.filter((part) => part.match).map((part) => part.text)).toEqual([
      "INV-1042",
      "1,200.00",
    ]);
    expect(parts.map((part) => part.text).join("")).toBe("INV-1042 total $1,200.00");
  });

  it("returns a single unmatched segment when no terms match", () => {
    expect(splitHighlight("hello", [])).toEqual([{ text: "hello", match: false }]);
    expect(splitHighlight("hello", ["xyz"])).toEqual([{ text: "hello", match: false }]);
    expect(splitHighlight("", ["a"])).toEqual([]);
  });
});
