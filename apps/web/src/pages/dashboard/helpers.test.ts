import { describe, expect, it } from "vitest";
import type { HealthOut, ReadyOut, StatsOverview, TimeseriesPoint } from "../../types";
import {
  buildKpis,
  buildSecondaryMetrics,
  buildSeveritySeries,
  buildStatusCounts,
  buildVolumeSeries,
  findingsChartSummary,
  formatSupplierTotal,
  severityCounts,
  shortDayLabel,
  systemHealthState,
  topSuppliers,
  volumeChartSummary,
} from "./helpers";

function makeStats(overrides: Partial<StatsOverview> = {}): StatsOverview {
  return {
    total_documents: 12,
    by_status: { completed: 9, processing: 1, queued: 1, failed: 1 },
    by_type: {},
    by_review_status: { pending: 3, approved: 6, auto_approved: 2, in_review: 1 },
    needs_review: 3,
    total_pages: 21,
    ocr_pages: 4,
    queue_depth: 2,
    jobs: { queued: 1, running: 1, succeeded: 9, failed: 1 },
    processing_p50_ms: 420,
    processing_p95_ms: 2400,
    processing_count: 9,
    findings_open: 4,
    findings_by_rule: {},
    findings_by_severity: { error: 1, warning: 2, info: 1 },
    top_suppliers: [],
    daily_volume: [],
    generated_at: "2026-12-23T10:15:00Z",
    ...overrides,
  };
}

function makePoint(date: string, overrides: Partial<TimeseriesPoint> = {}): TimeseriesPoint {
  return {
    date,
    documents: 2,
    completed: 1,
    failed: 0,
    pages: 3,
    findings_created: 1,
    ...overrides,
  };
}

describe("buildKpis", () => {
  it("returns four KPI cards with stable test ids and links", () => {
    const kpis = buildKpis(makeStats());
    expect(kpis.map((k) => k.testId)).toEqual([
      "kpi-total-documents",
      "kpi-needs-review",
      "kpi-open-findings",
      "kpi-queue-depth",
    ]);
    expect(kpis.map((k) => k.to)).toEqual([
      "/documents",
      "/review",
      "/documents?has_findings=true",
      "/jobs",
    ]);
  });

  it("does not count failed documents as waiting for review", () => {
    const kpis = buildKpis(
      makeStats({
        needs_review: 2,
        by_review_status: { pending: 3, approved: 6, auto_approved: 1 },
      }),
    );
    const needs = kpis.find((k) => k.key === "needs-review");
    expect(needs?.value).toBe("2");
    expect(needs?.helper).toBe("2 documents waiting for review · 1 document failed or unprocessed");
  });

  it("reports failed/unprocessed docs when nothing needs review", () => {
    const kpis = buildKpis(
      makeStats({
        needs_review: 0,
        by_review_status: { pending: 1, approved: 8 },
      }),
    );
    const needs = kpis.find((k) => k.key === "needs-review");
    expect(needs?.helper).toBe("1 document failed or unprocessed");
  });

  it("summarises findings by severity and queue state", () => {
    const kpis = buildKpis(makeStats());
    const findings = kpis.find((k) => k.key === "open-findings");
    const queue = kpis.find((k) => k.key === "queue-depth");
    expect(findings?.value).toBe("4");
    expect(findings?.helper).toBe("1 error · 2 warnings · 1 info");
    expect(queue?.value).toBe("2");
    expect(queue?.helper).toBe("1 queued · 1 processing");
  });

  it("handles a brand-new library at zero gracefully", () => {
    const kpis = buildKpis(
      makeStats({
        total_documents: 0,
        by_status: {},
        by_review_status: {},
        needs_review: 0,
        total_pages: 0,
        ocr_pages: 0,
        queue_depth: 0,
        jobs: {},
        processing_p50_ms: null,
        processing_p95_ms: null,
        processing_count: 0,
        findings_open: 0,
        findings_by_severity: {},
        top_suppliers: [],
      }),
    );
    expect(kpis[0].value).toBe("0");
    expect(kpis[0].helper).toBe("Upload a document to get started");
    expect(kpis[1].helper).toBe("Nothing waiting for review");
    expect(kpis[2].helper).toBe("No open findings");
    expect(kpis[3].helper).toBe("Nothing waiting in the queue");
  });

  it("uses singular wording for a single open finding", () => {
    const kpis = buildKpis(
      makeStats({ findings_open: 1, findings_by_severity: { warning: 1 } }),
    );
    expect(kpis[2].helper).toBe("1 warning");
  });
});

describe("buildSecondaryMetrics", () => {
  it("formats pages and processing percentiles", () => {
    const metrics = buildSecondaryMetrics(makeStats());
    expect(metrics.map((m) => [m.label, m.value])).toEqual([
      ["Pages total", "21"],
      ["Pages read by OCR", "4"],
      ["Typical processing time", "420 ms"],
      ["Slowest 5% processing time", "2.4 s"],
    ]);
  });

  it("says when there are no completed jobs yet", () => {
    const metrics = buildSecondaryMetrics(
      makeStats({ processing_p50_ms: null, processing_p95_ms: null }),
    );
    expect(metrics[2].value).toBe("No completed jobs yet");
    expect(metrics[3].value).toBe("No completed jobs yet");
  });
});

describe("buildStatusCounts", () => {
  it("always returns completed, processing, queued and failed in order", () => {
    expect(buildStatusCounts(makeStats({ by_status: { completed: 5 } }))).toEqual([
      { key: "completed", label: "Completed", count: 5 },
      { key: "processing", label: "Processing", count: 0 },
      { key: "queued", label: "Queued", count: 0 },
      { key: "failed", label: "Failed", count: 0 },
    ]);
  });

  it("tolerates missing stats", () => {
    expect(buildStatusCounts(null).every((row) => row.count === 0)).toBe(true);
  });
});

describe("buildVolumeSeries", () => {
  it("uses short day labels and limits to the last N days", () => {
    const points = [
      makePoint("2026-12-20"),
      makePoint("2026-12-21"),
      makePoint("2026-12-22"),
      makePoint("2026-12-23", { documents: 5, completed: 4, failed: 1 }),
    ];
    const series = buildVolumeSeries(points, 2);
    expect(series).toEqual([
      { date: "2026-12-22", label: "22 Dec", documents: 2, completed: 1, failed: 0 },
      { date: "2026-12-23", label: "23 Dec", documents: 5, completed: 4, failed: 1 },
    ]);
    const full = buildVolumeSeries(points);
    expect(full).toHaveLength(4);
    expect(full[3]).toEqual({
      date: "2026-12-23",
      label: "23 Dec",
      documents: 5,
      completed: 4,
      failed: 1,
    });
  });

  it("handles missing points and summarises totals", () => {
    expect(buildVolumeSeries(null)).toEqual([]);
    expect(volumeChartSummary([])).toBe("No document volume in this period.");
    const series = buildVolumeSeries([
      makePoint("2026-12-22", { documents: 3, completed: 2, failed: 1 }),
      makePoint("2026-12-23", { documents: 1, completed: 1, failed: 0 }),
    ]);
    expect(volumeChartSummary(series)).toBe(
      "Documents per day over the last 2 days: 4 documents received, 3 completed, 1 failed.",
    );
  });
});

describe("shortDayLabel", () => {
  it("formats date-only and ISO datetime strings", () => {
    expect(shortDayLabel("2026-01-05")).toBe("5 Jan");
    expect(shortDayLabel("2026-12-23T09:00:00Z")).toBe("23 Dec");
    expect(shortDayLabel("not-a-date")).toBe("not-a-date");
    expect(shortDayLabel("")).toBe("—");
  });
});

describe("findings severity series", () => {
  it("maps error, warning and info counts in order", () => {
    const series = buildSeveritySeries(
      makeStats({ findings_by_severity: { error: 2, warning: 0, info: 5 } }),
    );
    expect(series).toEqual([
      { key: "error", label: "Error", count: 2 },
      { key: "warning", label: "Warning", count: 0 },
      { key: "info", label: "Info", count: 5 },
    ]);
    expect(findingsChartSummary(series)).toBe(
      "Open findings by severity: 2 error, 0 warning, 5 info.",
    );
  });

  it("summarises an empty findings state", () => {
    const series = buildSeveritySeries(makeStats({ findings_by_severity: {} }));
    expect(series.every((item) => item.count === 0)).toBe(true);
    expect(findingsChartSummary(series)).toBe("No open findings.");
    expect(severityCounts(null)).toEqual({ error: 0, warning: 0, info: 0 });
  });
});

describe("supplier helpers", () => {
  it("formats totals without a currency symbol or code", () => {
    expect(formatSupplierTotal(1234.5)).toBe("1,234.50");
    expect(formatSupplierTotal(0)).toBe("0.00");
    expect(formatSupplierTotal(null)).toBe("—");
    expect(formatSupplierTotal(undefined)).toBe("—");
    expect(formatSupplierTotal(Number.NaN)).toBe("—");
  });

  it("returns at most five top suppliers by default", () => {
    const stats = makeStats({
      top_suppliers: Array.from({ length: 7 }, (_, index) => ({
        supplier: `Supplier ${index + 1}`,
        documents: index + 1,
        total: (index + 1) * 100,
      })),
    });
    const top = topSuppliers(stats);
    expect(top).toHaveLength(5);
    expect(top[0].supplier).toBe("Supplier 1");
    expect(topSuppliers(stats, 2)).toHaveLength(2);
    expect(topSuppliers(null)).toEqual([]);
  });
});

describe("systemHealthState", () => {
  const okHealth: HealthOut = { status: "ok", service: "ledgerlens", version: "0.2.0" };
  const okReady: ReadyOut = { status: "ready", checks: { database: true } };

  it("is Healthy when health and readiness both pass", () => {
    const state = systemHealthState(okHealth, okReady);
    expect(state.overall).toBe("healthy");
    expect(state.label).toBe("Healthy");
    expect(state.databaseReady).toBe(true);
  });

  it("is Degraded when health passes but the database is not ready", () => {
    const state = systemHealthState(okHealth, {
      status: "not_ready",
      checks: { database: false },
    });
    expect(state.overall).toBe("degraded");
    expect(state.label).toBe("Degraded");
    expect(state.databaseReady).toBe(false);
  });

  it("is Degraded when readiness is missing but health passes", () => {
    expect(systemHealthState(okHealth, undefined).overall).toBe("degraded");
  });

  it("is Unavailable when neither check responds", () => {
    const state = systemHealthState(undefined, undefined);
    expect(state.overall).toBe("unavailable");
    expect(state.label).toBe("Unavailable");
    expect(state.databaseReady).toBeNull();
  });

  it("is Unavailable when both checks fail", () => {
    const state = systemHealthState(
      { status: "error", service: "ledgerlens", version: "0.2.0" },
      { status: "not_ready", checks: { database: false } },
    );
    expect(state.overall).toBe("unavailable");
    expect(state.databaseReady).toBe(false);
  });
});
