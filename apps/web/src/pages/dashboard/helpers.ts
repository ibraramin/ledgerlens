/**
 * Pure view-model helpers for the Dashboard page. No React, no fetching —
 * everything here is deterministic and unit-tested in helpers.test.ts.
 */
import type {
  HealthOut,
  ReadyOut,
  StatsOverview,
  TimeseriesPoint,
  TopSupplierOut,
} from "../../types";
import { DOCUMENT_STATUS_LABELS } from "../../lib/domain";
import { fmtDurationMs, fmtMoney, fmtNumber } from "../../lib/format";

const MONTHS_SHORT = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

function countLabel(count: number, singular: string, plural = `${singular}s`): string {
  return `${fmtNumber(count)} ${count === 1 ? singular : plural}`;
}

// ---------------------------------------------------------------------------
// KPI cards
// ---------------------------------------------------------------------------

export type KpiKey = "total-documents" | "needs-review" | "open-findings" | "queue-depth";

export interface KpiModel {
  key: KpiKey;
  testId: string;
  label: string;
  value: string;
  helper: string;
  to: string;
}

export interface SeverityCounts {
  error: number;
  warning: number;
  info: number;
}

export function severityCounts(
  stats: Pick<StatsOverview, "findings_by_severity"> | null | undefined,
): SeverityCounts {
  const raw = stats?.findings_by_severity ?? {};
  const read = (key: string): number => {
    const value = raw[key];
    return typeof value === "number" && Number.isFinite(value) ? value : 0;
  };
  return { error: read("error"), warning: read("warning"), info: read("info") };
}

function findingsHelper(stats: StatsOverview): string {
  if (stats.findings_open <= 0) return "No open findings";
  const counts = severityCounts(stats);
  const parts: string[] = [];
  if (counts.error > 0) parts.push(countLabel(counts.error, "error"));
  if (counts.warning > 0) parts.push(countLabel(counts.warning, "warning"));
  if (counts.info > 0) parts.push(countLabel(counts.info, "info"));
  if (parts.length === 0) return countLabel(stats.findings_open, "finding") + " open";
  return parts.join(" · ");
}

function queueHelper(stats: StatsOverview): string {
  if (stats.queue_depth <= 0) return "Nothing waiting in the queue";
  const queued = stats.jobs?.queued ?? 0;
  const running = stats.jobs?.running ?? 0;
  return `${fmtNumber(queued)} queued · ${fmtNumber(running)} processing`;
}

export function buildKpis(stats: StatsOverview): KpiModel[] {
  const completed = stats.by_status?.completed ?? 0;
  const needsReview = stats.needs_review;
  // by_review_status.pending also counts failed/unprocessed docs (never shown as
  // waiting-for-review); keep the helper consistent with the needs_review count.
  const outstanding = Math.max(0, (stats.by_review_status?.pending ?? 0) - needsReview);
  const needsReviewHelper =
    needsReview > 0
      ? `${countLabel(needsReview, "document")} waiting for review${
          outstanding > 0 ? ` · ${countLabel(outstanding, "document")} failed or unprocessed` : ""
        }`
      : outstanding > 0
        ? `${countLabel(outstanding, "document")} failed or unprocessed`
        : "Nothing waiting for review";
  const totalHelper =
    stats.total_documents === 0
      ? "Upload a document to get started"
      : `${countLabel(completed, "completed document")} · ${countLabel(stats.total_pages, "page")}`;

  return [
    {
      key: "total-documents",
      testId: "kpi-total-documents",
      label: "Total documents",
      value: fmtNumber(stats.total_documents),
      helper: totalHelper,
      to: "/documents",
    },
    {
      key: "needs-review",
      testId: "kpi-needs-review",
      label: "Needs review",
      value: fmtNumber(stats.needs_review),
      helper: needsReviewHelper,
      to: "/review",
    },
    {
      key: "open-findings",
      testId: "kpi-open-findings",
      label: "Open findings",
      value: fmtNumber(stats.findings_open),
      helper: findingsHelper(stats),
      to: "/documents?has_findings=true",
    },
    {
      key: "queue-depth",
      testId: "kpi-queue-depth",
      label: "Queue depth",
      value: fmtNumber(stats.queue_depth),
      helper: queueHelper(stats),
      to: "/jobs",
    },
  ];
}

// ---------------------------------------------------------------------------
// Secondary metrics
// ---------------------------------------------------------------------------

export interface SecondaryMetric {
  key: string;
  label: string;
  value: string;
}

const NO_JOBS_YET = "No completed jobs yet";

export function buildSecondaryMetrics(stats: StatsOverview): SecondaryMetric[] {
  const p50 = stats.processing_p50_ms;
  const p95 = stats.processing_p95_ms;
  return [
    { key: "pages", label: "Pages total", value: fmtNumber(stats.total_pages) },
    { key: "ocr-pages", label: "Pages read by OCR", value: fmtNumber(stats.ocr_pages) },
    {
      key: "p50",
      label: "Typical processing time",
      value: p50 === null || p50 === undefined ? NO_JOBS_YET : fmtDurationMs(p50),
    },
    {
      key: "p95",
      label: "Slowest 5% processing time",
      value: p95 === null || p95 === undefined ? NO_JOBS_YET : fmtDurationMs(p95),
    },
  ];
}

export interface StatusCount {
  key: string;
  label: string;
  count: number;
}

const STATUS_ORDER = ["completed", "processing", "queued", "failed"] as const;

export function buildStatusCounts(
  stats: Pick<StatsOverview, "by_status"> | null | undefined,
): StatusCount[] {
  const raw = stats?.by_status ?? {};
  return STATUS_ORDER.map((key) => ({
    key,
    label: DOCUMENT_STATUS_LABELS[key] ?? key,
    count: typeof raw[key] === "number" ? raw[key] : 0,
  }));
}

// ---------------------------------------------------------------------------
// Volume chart
// ---------------------------------------------------------------------------

export interface VolumePoint {
  date: string;
  label: string;
  documents: number;
  completed: number;
  failed: number;
}

/** `2026-12-23` (or an ISO datetime) -> `23 Dec`. Falls back to the raw value. */
export function shortDayLabel(date: string | null | undefined): string {
  const raw = (date ?? "").trim();
  if (!raw) return "—";
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(raw);
  if (!match) return raw;
  const month = MONTHS_SHORT[Number(match[2]) - 1] ?? match[2];
  const day = Number(match[3]);
  return `${day} ${month}`;
}

export function buildVolumeSeries(
  points: readonly TimeseriesPoint[] | null | undefined,
  days = 14,
): VolumePoint[] {
  const all = points ?? [];
  const window = days > 0 ? all.slice(-days) : all;
  return window.map((point) => ({
    date: point.date,
    label: shortDayLabel(point.date),
    documents: point.documents,
    completed: point.completed,
    failed: point.failed,
  }));
}

export function volumeChartSummary(series: readonly VolumePoint[]): string {
  if (series.length === 0) return "No document volume in this period.";
  const totals = series.reduce(
    (acc, point) => ({
      documents: acc.documents + point.documents,
      completed: acc.completed + point.completed,
      failed: acc.failed + point.failed,
    }),
    { documents: 0, completed: 0, failed: 0 },
  );
  return `Documents per day over the last ${series.length} days: ${countLabel(
    totals.documents,
    "document",
  )} received, ${fmtNumber(totals.completed)} completed, ${fmtNumber(totals.failed)} failed.`;
}

// ---------------------------------------------------------------------------
// Findings-by-severity chart
// ---------------------------------------------------------------------------

export type SeverityKey = "error" | "warning" | "info";

export interface SeverityDatum {
  key: SeverityKey;
  label: string;
  count: number;
}

export function buildSeveritySeries(
  stats: Pick<StatsOverview, "findings_by_severity"> | null | undefined,
): SeverityDatum[] {
  const counts = severityCounts(stats);
  return [
    { key: "error", label: "Error", count: counts.error },
    { key: "warning", label: "Warning", count: counts.warning },
    { key: "info", label: "Info", count: counts.info },
  ];
}

export function findingsChartSummary(series: readonly SeverityDatum[]): string {
  const total = series.reduce((sum, item) => sum + item.count, 0);
  if (total === 0) return "No open findings.";
  return `Open findings by severity: ${series
    .map((item) => `${fmtNumber(item.count)} ${item.label.toLowerCase()}`)
    .join(", ")}.`;
}

// ---------------------------------------------------------------------------
// Top suppliers
// ---------------------------------------------------------------------------

/** Totals arrive without a currency; format as a plain number, no code/symbol. */
export function formatSupplierTotal(total: number | null | undefined): string {
  if (total === null || total === undefined || Number.isNaN(total)) return "—";
  return fmtMoney(total, null);
}

export function topSuppliers(
  stats: Pick<StatsOverview, "top_suppliers"> | null | undefined,
  limit = 5,
): TopSupplierOut[] {
  const list = stats?.top_suppliers ?? [];
  return list.slice(0, Math.max(0, limit));
}

// ---------------------------------------------------------------------------
// System health
// ---------------------------------------------------------------------------

export type SystemHealthOverall = "healthy" | "degraded" | "unavailable";

export interface SystemHealthState {
  overall: SystemHealthOverall;
  label: "Healthy" | "Degraded" | "Unavailable";
  description: string;
  databaseReady: boolean | null;
}

export function systemHealthState(
  health: HealthOut | null | undefined,
  ready: ReadyOut | null | undefined,
): SystemHealthState {
  const healthOk = typeof health?.status === "string" && health.status.toLowerCase() === "ok";
  const checks = ready?.checks ?? null;
  const checkValues = checks ? Object.values(checks) : [];
  const databaseReady =
    checks && typeof checks.database === "boolean" ? checks.database : null;
  const readyStatus = ready?.status?.toLowerCase();
  const readyOk =
    Boolean(ready) &&
    (readyStatus === "ready" || readyStatus === "ok") &&
    checkValues.every(Boolean);

  if (healthOk && readyOk) {
    return {
      overall: "healthy",
      label: "Healthy",
      description: "The local service and database are responding.",
      databaseReady,
    };
  }
  if (!healthOk && !readyOk) {
    return {
      overall: "unavailable",
      label: "Unavailable",
      description: "The local service isn't responding. Check that it is running.",
      databaseReady,
    };
  }
  if (!readyOk) {
    return {
      overall: "degraded",
      label: "Degraded",
      description: "The service is running, but the database is not ready.",
      databaseReady,
    };
  }
  return {
    overall: "degraded",
    label: "Degraded",
    description:
      "The service readiness check passed, but the health check did not respond.",
    databaseReady,
  };
}
