import { describe, expect, it } from "vitest";
import type { Finding } from "../../types";
import {
  QUEUE_SHORTCUTS,
  QUEUE_SHORTCUT_HINT,
  buildReviewQueueParams,
  confidenceScore,
  findingComparison,
  nextRowIndex,
  nextSelectedAfterRemoval,
  reviewReason,
  shouldHandleQueueShortcut,
  sortOpenFindings,
  summarizeFindings,
} from "./helpers";

function makeFinding(overrides: Partial<Finding>): Finding {
  return {
    id: 1,
    rule_code: "TOTAL_MISMATCH",
    severity: "warning",
    field: "total",
    message: "Total doesn't add up.",
    expected: null,
    actual: null,
    status: "open",
    record_index: 0,
    blocks_auto_approval: false,
    resolution_note: null,
    resolved_by: null,
    resolved_at: null,
    extraction_version: 1,
    detail: null,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

describe("buildReviewQueueParams", () => {
  it("requests completed documents needing review, oldest first", () => {
    expect(buildReviewQueueParams("")).toEqual({
      status: "completed",
      needs_review: true,
      limit: 100,
      sort: "created_at",
      order: "asc",
    });
  });

  it("adds doc_type only when set", () => {
    expect(buildReviewQueueParams(" invoice ").doc_type).toBe("invoice");
    expect(buildReviewQueueParams("receipt")).toEqual({
      status: "completed",
      needs_review: true,
      doc_type: "receipt",
      limit: 100,
      sort: "created_at",
      order: "asc",
    });
    expect("doc_type" in buildReviewQueueParams("")).toBe(false);
  });
});

describe("nextRowIndex", () => {
  it("moves down/up and clamps at both ends", () => {
    expect(nextRowIndex(0, 5, 1)).toBe(1);
    expect(nextRowIndex(2, 5, -1)).toBe(1);
    expect(nextRowIndex(4, 5, 1)).toBe(4);
    expect(nextRowIndex(0, 5, -1)).toBe(0);
  });

  it("lands on the first row when nothing is selected", () => {
    expect(nextRowIndex(-1, 5, 1)).toBe(0);
    expect(nextRowIndex(-1, 5, -1)).toBe(0);
    expect(nextRowIndex(Number.NaN, 5, 1)).toBe(0);
  });

  it("clamps out-of-range indexes and handles empty queues", () => {
    expect(nextRowIndex(10, 5, 1)).toBe(4);
    expect(nextRowIndex(10, 5, -1)).toBe(3);
    expect(nextRowIndex(0, 0, 1)).toBe(-1);
    expect(nextRowIndex(0, -3, 1)).toBe(-1);
  });
});

describe("shouldHandleQueueShortcut", () => {
  it("allows keys on the list and its option rows", () => {
    const list = document.createElement("div");
    list.setAttribute("role", "listbox");
    const row = document.createElement("div");
    row.setAttribute("role", "option");
    row.tabIndex = 0;
    list.appendChild(row);
    document.body.appendChild(list);

    expect(shouldHandleQueueShortcut({ key: "j", target: row }, row)).toBe(true);
    expect(shouldHandleQueueShortcut({ key: "?" }, list)).toBe(true);
    list.remove();
  });

  it("ignores form controls, links, buttons and dialogs", () => {
    const input = document.createElement("input");
    const textarea = document.createElement("textarea");
    const select = document.createElement("select");
    const button = document.createElement("button");
    const link = document.createElement("a");
    link.href = "/documents/1";
    const editable = document.createElement("div");
    editable.setAttribute("contenteditable", "true");
    const dialog = document.createElement("div");
    dialog.setAttribute("role", "dialog");
    const inner = document.createElement("span");
    dialog.appendChild(inner);

    for (const el of [input, textarea, select, button, link, editable]) {
      expect(shouldHandleQueueShortcut({ key: "j", target: el }, el)).toBe(false);
    }
    expect(shouldHandleQueueShortcut({ key: "j", target: inner }, inner)).toBe(false);
    // Child of a button (e.g. an icon) is also ignored.
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    button.appendChild(svg);
    expect(shouldHandleQueueShortcut({ key: "Enter", target: svg }, svg)).toBe(false);
  });

  it("ignores modifier combinations", () => {
    const row = document.createElement("div");
    row.setAttribute("role", "option");
    expect(shouldHandleQueueShortcut({ key: "j", metaKey: true, target: row }, row)).toBe(false);
    expect(shouldHandleQueueShortcut({ key: "a", ctrlKey: true, target: row }, row)).toBe(false);
    expect(shouldHandleQueueShortcut({ key: "k", altKey: true, target: row }, row)).toBe(false);
    expect(shouldHandleQueueShortcut({ key: "j", shiftKey: true, target: row }, row)).toBe(true);
  });

  it("allows keys when the target is null (window/document)", () => {
    expect(shouldHandleQueueShortcut({ key: "j", target: null }, null)).toBe(true);
  });
});

describe("findings helpers", () => {
  it("keeps only open findings and orders blocking first, then severity, then id", () => {
    const findings: Finding[] = [
      makeFinding({ id: 5, severity: "info", rule_code: "CURRENCY_MISSING" }),
      makeFinding({ id: 4, severity: "warning", status: "resolved" }),
      makeFinding({ id: 3, severity: "error", blocks_auto_approval: true, rule_code: "TOTAL_MISMATCH" }),
      makeFinding({ id: 2, severity: "warning" }),
      makeFinding({ id: 1, severity: "error" }),
      makeFinding({ id: 6, severity: "warning", blocks_auto_approval: true }),
    ];
    const sorted = sortOpenFindings(findings);
    expect(sorted.map((f) => f.id)).toEqual([3, 6, 1, 2, 5]);
  });

  it("does not mutate the input array", () => {
    const findings = [makeFinding({ id: 2 }), makeFinding({ id: 1 })];
    const before = findings.map((f) => f.id);
    sortOpenFindings(findings);
    expect(findings.map((f) => f.id)).toEqual(before);
  });

  it("summarizes open findings with counts and the top plain label", () => {
    const summary = summarizeFindings([
      makeFinding({ id: 1, severity: "error", blocks_auto_approval: true, rule_code: "TOTAL_MISMATCH" }),
      makeFinding({ id: 2, severity: "warning" }),
      makeFinding({ id: 3, severity: "info" }),
      makeFinding({ id: 4, severity: "error", status: "ignored" }),
    ]);
    expect(summary.open).toBe(3);
    expect(summary.blocking).toBe(1);
    expect(summary.errors).toBe(1);
    expect(summary.warnings).toBe(1);
    expect(summary.infos).toBe(1);
    expect(summary.top?.id).toBe(1);
    expect(summary.topLabel).toBe("Total doesn't add up");
  });

  it("returns an empty summary when nothing is open", () => {
    expect(summarizeFindings([])).toEqual({
      open: 0,
      blocking: 0,
      errors: 0,
      warnings: 0,
      infos: 0,
      top: null,
      topLabel: null,
    });
  });

  it("trims expected/actual comparison values", () => {
    expect(findingComparison({ expected: " 1.00 ", actual: "  " })).toEqual({
      expected: "1.00",
      actual: null,
    });
    expect(findingComparison({ expected: null, actual: "2.00" })).toEqual({
      expected: null,
      actual: "2.00",
    });
  });

  it("reads confidence scores only when numeric", () => {
    const conf = { total: 0.92, supplier_name: 0, invoice_number: Number.NaN };
    expect(confidenceScore(conf, "total")).toBe(0.92);
    expect(confidenceScore(conf, "supplier_name")).toBe(0);
    expect(confidenceScore(conf, "invoice_number")).toBeNull();
    expect(confidenceScore(conf, "invoice_date")).toBeNull();
    expect(confidenceScore(null, "total")).toBeNull();
  });
});

describe("reviewReason", () => {
  it("prefers possible duplicate, then needs review, then review status", () => {
    expect(
      reviewReason({ is_near_duplicate: true, needs_review: true, review_status: "pending" }),
    ).toBe("Possible duplicate");
    expect(
      reviewReason({ is_near_duplicate: false, needs_review: true, review_status: "pending" }),
    ).toBe("Needs review");
    expect(
      reviewReason({ is_near_duplicate: false, needs_review: false, review_status: "in_review" }),
    ).toBe("In review");
  });
});

describe("nextSelectedAfterRemoval", () => {
  const ids = ["a", "b", "c"];

  it("selects the row that slides into the removed slot", () => {
    expect(nextSelectedAfterRemoval(ids, "a")).toBe("b");
    expect(nextSelectedAfterRemoval(ids, "b")).toBe("c");
  });

  it("selects the new last row when the last row is removed", () => {
    expect(nextSelectedAfterRemoval(ids, "c")).toBe("b");
  });

  it("returns null for the last remaining row or unknown ids", () => {
    expect(nextSelectedAfterRemoval(["a"], "a")).toBeNull();
    expect(nextSelectedAfterRemoval([], "a")).toBeNull();
    expect(nextSelectedAfterRemoval(ids, "zzz")).toBe("a");
  });
});

describe("shortcut metadata", () => {
  it("lists shortcuts for the help dialog and the hint bar", () => {
    expect(QUEUE_SHORTCUTS.map((item) => item.keys[0])).toEqual(["j", "k", "Enter", "a", "?", "Esc"]);
    expect(QUEUE_SHORTCUT_HINT).toBe("j / k move · Enter open · a approve · ? shortcuts");
  });
});
