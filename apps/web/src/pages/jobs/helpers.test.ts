import { describe, expect, it } from "vitest";
import type { JobOut, JobReprocessOut } from "../../types";
import {
  EMPTY_JOB_FILTERS,
  JOB_PAGE_SIZE,
  applyReprocessResult,
  hasJobFilters,
  jobCounts,
  jobDocumentLabel,
  jobDurationLabel,
  jobDurationMs,
  jobFilterParams,
  jobsSummaryLine,
  jobStatusTone,
  reprocessFailedTitle,
  shortJobId,
} from "./helpers";

const baseJob: JobOut = {
  id: "job-12345678-aaaa-bbbb-cccc-ddddeeeeffff",
  document_id: "doc-12345678-aaaa-bbbb-cccc-ddddeeeeffff",
  type: "process",
  status: "failed",
  attempt: 2,
  max_attempts: 3,
  queue: "doc",
  worker: "worker-1",
  error_code: "EXTRACTION_FAILED",
  error_message: "LLM did not respond",
  queued_at: "2026-03-27T10:00:00Z",
  started_at: "2026-03-27T10:00:01Z",
  finished_at: "2026-03-27T10:00:03Z",
};

describe("jobStatusTone", () => {
  it("maps known statuses to badge tones", () => {
    expect(jobStatusTone("succeeded")).toBe("success");
    expect(jobStatusTone("failed")).toBe("danger");
    expect(jobStatusTone("queued")).toBe("neutral");
    expect(jobStatusTone("processing")).toBe("info");
    expect(jobStatusTone("running")).toBe("info");
    expect(jobStatusTone("retrying")).toBe("info");
    expect(jobStatusTone("cancelled")).toBe("neutral");
    expect(jobStatusTone("something-new")).toBe("neutral");
    expect(jobStatusTone(null)).toBe("neutral");
  });
});

describe("jobDurationMs / jobDurationLabel", () => {
  it("computes finished minus started", () => {
    expect(jobDurationMs(baseJob)).toBe(2000);
    expect(jobDurationLabel(baseJob)).toBe("2.0 s");
  });

  it("uses now while a job is still running", () => {
    const running = { started_at: "2026-03-27T10:00:00Z", finished_at: null };
    const now = Date.parse("2026-03-27T10:00:01.250Z");
    expect(jobDurationMs(running, now)).toBe(1250);
    expect(jobDurationLabel(running, now)).toBe("1.3 s");
  });

  it("returns no duration for unstarted jobs and clamps clock skew", () => {
    expect(jobDurationMs({ started_at: null, finished_at: null })).toBeNull();
    expect(jobDurationLabel({ started_at: null, finished_at: null })).toBe("—");
    expect(
      jobDurationMs({
        started_at: "2026-03-27T10:00:05Z",
        finished_at: "2026-03-27T10:00:01Z",
      }),
    ).toBe(0);
  });
});

describe("jobFilterParams / hasJobFilters", () => {
  it("omits empty filters and clamps offset", () => {
    expect(jobFilterParams(EMPTY_JOB_FILTERS, 0)).toEqual({
      limit: JOB_PAGE_SIZE,
      offset: 0,
    });
    expect(jobFilterParams(EMPTY_JOB_FILTERS, -5)).toEqual({
      limit: JOB_PAGE_SIZE,
      offset: 0,
    });
    expect(hasJobFilters(EMPTY_JOB_FILTERS)).toBe(false);
  });

  it("passes trimmed filters and paging through", () => {
    expect(
      jobFilterParams({ status: "failed", type: " reprocess ", queue: "doc" }, 50, 25),
    ).toEqual({
      status: "failed",
      type: "reprocess",
      queue: "doc",
      limit: 25,
      offset: 50,
    });
    expect(hasJobFilters({ ...EMPTY_JOB_FILTERS, queue: "doc" })).toBe(true);
  });
});

describe("counts and summary", () => {
  it("counts shown rows by status", () => {
    const items = [
      { status: "failed" },
      { status: "failed" },
      { status: "queued" },
      { status: "processing" },
      { status: "succeeded" },
    ];
    expect(jobCounts(items)).toEqual({ shown: 5, failed: 2, queued: 1, processing: 1 });
    expect(jobsSummaryLine(items)).toBe("5 shown · 2 failed on this page");
    expect(jobsSummaryLine([])).toBe("0 shown · 0 failed on this page");
  });
});

describe("applyReprocessResult", () => {
  const result: JobReprocessOut = {
    source_job_id: baseJob.id,
    job_id: "new-job-9999",
    document_id: baseJob.document_id,
    status: "queued",
  };

  it("inserts a queued reprocess job at the top derived from the failed source", () => {
    const next = applyReprocessResult([baseJob], result);
    expect(next).toHaveLength(2);
    expect(next[0]).toMatchObject({
      id: "new-job-9999",
      document_id: baseJob.document_id,
      type: "reprocess",
      status: "queued",
      attempt: 1,
      worker: null,
      error_code: null,
      error_message: null,
      started_at: null,
      finished_at: null,
    });
    expect(next[1]).toBe(baseJob);
  });

  it("returns the original array when the source row is not on the page", () => {
    const items = [baseJob];
    const next = applyReprocessResult(items, { ...result, source_job_id: "missing" });
    expect(next).toBe(items);
  });
});

describe("reprocessFailedTitle", () => {
  it("reports requeued count or the empty message", () => {
    expect(reprocessFailedTitle(0)).toBe("No failed jobs to reprocess");
    expect(reprocessFailedTitle(3)).toBe("+3 failed job(s) requeued");
  });
});

describe("jobDocumentLabel / shortJobId", () => {
  it("prefers the filename, then supplier and invoice, then a short id", () => {
    expect(
      jobDocumentLabel(
        { supplier_name: "Acme", invoice_number: "INV-1", filename: "invoice.pdf" },
        "123e4567-e89b",
      ),
    ).toBe("invoice.pdf");
    expect(
      jobDocumentLabel(
        { supplier_name: "Acme", invoice_number: "INV-1", filename: "" },
        "123e4567-e89b",
      ),
    ).toBe("Acme · INV-1");
    expect(
      jobDocumentLabel({ supplier_name: null, invoice_number: null, filename: "" }, "123e4567-e89b"),
    ).toBe("123e4567");
    expect(jobDocumentLabel(null, "123e4567-e89b")).toBe("123e4567");
    expect(shortJobId("123e4567-e89b")).toBe("123e4567");
    expect(shortJobId("")).toBe("—");
  });
});
