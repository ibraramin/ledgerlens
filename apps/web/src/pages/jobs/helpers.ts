import type { BadgeTone } from "../../components/ui";
import type {
  DocumentSummary,
  JobListParams,
  JobOut,
  JobReprocessOut,
} from "../../types";
import { fmtDurationMs } from "../../lib/format";

export interface JobFilters {
  status: string;
  type: string;
  queue: string;
}

export const EMPTY_JOB_FILTERS: JobFilters = { status: "", type: "", queue: "" };

export const JOB_PAGE_SIZE = 50;

export const JOB_STATUS_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "", label: "All statuses" },
  { value: "queued", label: "Queued" },
  { value: "processing", label: "Processing" },
  { value: "succeeded", label: "Succeeded" },
  { value: "failed", label: "Failed" },
  { value: "cancelled", label: "Cancelled" },
];

export const JOB_TYPE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "", label: "All types" },
  { value: "process", label: "Process document" },
  { value: "reprocess", label: "Reprocess document" },
];

export const JOB_QUEUE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "", label: "All queues" },
  { value: "doc", label: "Documents queue" },
  { value: "llm", label: "LLM queue" },
];

/** Badge tone for a job status; labels come from `jobStatusLabel` so vocabulary stays single. */
export function jobStatusTone(status: string | null | undefined): BadgeTone {
  const key = (status ?? "").trim().toLowerCase();
  if (key === "succeeded" || key === "success" || key === "completed") return "success";
  if (key === "failed") return "danger";
  if (key === "processing" || key === "running" || key === "started") return "info";
  if (key === "retrying") return "info";
  return "neutral";
}

/**
 * Elapsed time from `started_at` to `finished_at` (or `now` while still running).
 * Jobs that have not started yet have no duration.
 */
export function jobDurationMs(job: Pick<JobOut, "started_at" | "finished_at">, now: number = Date.now()): number | null {
  if (!job.started_at) return null;
  const started = Date.parse(job.started_at);
  if (!Number.isFinite(started)) return null;
  const finished = job.finished_at ? Date.parse(job.finished_at) : now;
  if (!Number.isFinite(finished)) return null;
  return Math.max(0, finished - started);
}

export function jobDurationLabel(
  job: Pick<JobOut, "started_at" | "finished_at">,
  now: number = Date.now(),
): string {
  const ms = jobDurationMs(job, now);
  return ms === null ? "—" : fmtDurationMs(ms);
}

export function hasJobFilters(filters: JobFilters): boolean {
  return Boolean(filters.status.trim() || filters.type.trim() || filters.queue.trim());
}

/** Map UI filters + paging into the jobs API query (empty filters omitted). */
export function jobFilterParams(
  filters: JobFilters,
  offset: number,
  limit: number = JOB_PAGE_SIZE,
): JobListParams {
  const params: JobListParams = {
    limit,
    offset: Math.max(0, Math.trunc(offset) || 0),
  };
  if (filters.status.trim()) params.status = filters.status.trim();
  if (filters.type.trim()) params.type = filters.type.trim();
  if (filters.queue.trim()) params.queue = filters.queue.trim();
  return params;
}

export interface JobPageCounts {
  shown: number;
  failed: number;
  queued: number;
  processing: number;
}

export function jobCounts(items: readonly Pick<JobOut, "status">[]): JobPageCounts {
  return {
    shown: items.length,
    failed: items.filter((item) => item.status === "failed").length,
    queued: items.filter((item) => item.status === "queued").length,
    processing: items.filter((item) => item.status === "processing").length,
  };
}

export function jobsSummaryLine(items: readonly Pick<JobOut, "status">[]): string {
  const counts = jobCounts(items);
  return `${counts.shown} shown · ${counts.failed} failed on this page`;
}

/**
 * Optimistic page update after "Retry job": add the queued reprocess job at
 * the top of the list derived from the failed source row. Returns the same
 * array when the source row is not on this page.
 */
export function applyReprocessResult(
  items: readonly JobOut[],
  result: JobReprocessOut,
): JobOut[] {
  const source = items.find((item) => item.id === result.source_job_id);
  if (!source) return items as JobOut[];
  const queuedAt = new Date().toISOString();
  const optimistic: JobOut = {
    ...source,
    id: result.job_id,
    document_id: result.document_id,
    type: "reprocess",
    status: result.status,
    attempt: 1,
    worker: null,
    error_code: null,
    error_message: null,
    queued_at: queuedAt,
    started_at: null,
    finished_at: null,
  };
  return [optimistic, ...items];
}

export function reprocessFailedTitle(requeued: number): string {
  return requeued > 0 ? `+${requeued} failed job(s) requeued` : "No failed jobs to reprocess";
}

export function shortJobId(id: string | null | undefined): string {
  const text = (id ?? "").trim();
  return text ? text.slice(0, 8) : "—";
}

type JobDocumentIdentity = Pick<DocumentSummary, "supplier_name" | "invoice_number" | "filename">;

/** Document identity for the jobs table: filename first, then Supplier · Invoice, then short id. */
export function jobDocumentLabel(
  doc: JobDocumentIdentity | null | undefined,
  fallbackId: string,
): string {
  if (doc) {
    const filename = doc.filename?.trim() ?? "";
    if (filename) return filename;
    const supplier = doc.supplier_name?.trim() ?? "";
    const invoice = doc.invoice_number?.trim() ?? "";
    if (supplier && invoice) return `${supplier} · ${invoice}`;
    if (supplier) return supplier;
    if (invoice) return invoice;
  }
  return shortJobId(fallbackId);
}
