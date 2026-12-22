import { describe, expect, it } from "vitest";
import type { DocumentEventPayload } from "../../api/sse";
import type { DocumentSummary, StatusOut } from "../../types";
import {
  applyProgressEvent,
  applyStatusSnapshot,
  clearFinishedTracked,
  DEFAULT_MAX_UPLOAD_MB,
  failureHint,
  fileExtension,
  isAllowedExtension,
  removeTracked,
  resetTrackedForReprocess,
  shouldPoll,
  trackedFromSummary,
  upsertTracked,
  validateFiles,
  type TrackedDocument,
} from "./helpers";

const MB = 1024 * 1024;

function tracked(overrides: Partial<TrackedDocument> = {}): TrackedDocument {
  return {
    id: "doc-1",
    filename: "INV-1042.pdf",
    status: "queued",
    stage: "queued",
    progress: 0,
    error_code: null,
    error_message: null,
    ...overrides,
  };
}

describe("fileExtension / isAllowedExtension", () => {
  it("extracts lowercased extensions from basenames", () => {
    expect(fileExtension("INV-1042.pdf")).toBe("pdf");
    expect(fileExtension("scan.JPG")).toBe("jpg");
    expect(fileExtension("archive.tar.gz")).toBe("gz");
    expect(fileExtension("C:\\invoices\\march.XLSX")).toBe("xlsx");
    expect(fileExtension("folder.with.dot/file")).toBe("");
    expect(fileExtension("no-extension")).toBe("");
    expect(fileExtension(".pdf")).toBe("");
    expect(fileExtension("trailing.")).toBe("");
  });

  it("allows only the supported upload extensions", () => {
    for (const name of [
      "a.pdf",
      "a.png",
      "a.jpg",
      "a.jpeg",
      "a.tif",
      "a.tiff",
      "a.xlsx",
      "a.xls",
      "a.csv",
    ]) {
      expect(isAllowedExtension(name)).toBe(true);
    }
    expect(isAllowedExtension("a.txt")).toBe(false);
    expect(isAllowedExtension("a.exe")).toBe(false);
    expect(isAllowedExtension("a")).toBe(false);
    expect(isAllowedExtension("a.PDF")).toBe(true);
  });
});

describe("validateFiles", () => {
  it("keeps valid files and rejects unsupported, empty and oversized ones", () => {
    const files = [
      { name: "ok.pdf", size: 2048 },
      { name: "photo.jpeg", size: 1000 },
      { name: "notes.txt", size: 100 },
      { name: "empty.pdf", size: 0 },
      { name: "huge.pdf", size: 3 * MB },
      { name: "noext", size: 100 },
      { name: "sheet.csv", size: 10 },
    ];
    const result = validateFiles(files, { max_upload_mb: 2 });
    expect(result.accepted.map((f) => f.name)).toEqual(["ok.pdf", "photo.jpeg", "sheet.csv"]);
    expect(result.rejected.map((r) => r.name)).toEqual([
      "notes.txt",
      "empty.pdf",
      "huge.pdf",
      "noext",
    ]);
    expect(result.rejected[0].reason).toContain("Unsupported file type (.txt)");
    expect(result.rejected[0].reason).toContain("PDF, PNG/JPG/TIFF, XLSX, XLS or CSV");
    expect(result.rejected[1].reason).toContain("empty");
    expect(result.rejected[2].reason).toContain("2 MB limit");
    expect(result.rejected[3].reason).toContain("no extension");
  });

  it("accepts a file exactly at the size limit and falls back to 100 MB", () => {
    const atLimit = validateFiles([{ name: "max.pdf", size: 2 * MB }], { max_upload_mb: 2 });
    expect(atLimit.accepted).toHaveLength(1);

    const defaultLimit = validateFiles([{ name: "big.pdf", size: (DEFAULT_MAX_UPLOAD_MB + 1) * MB }]);
    expect(defaultLimit.accepted).toHaveLength(0);
    expect(defaultLimit.rejected[0].reason).toContain("100 MB limit");

    const invalidLimits = validateFiles([{ name: "small.pdf", size: 10 }], { max_upload_mb: 0 });
    expect(invalidLimits.accepted).toHaveLength(1);
  });

  it("handles null and undefined input", () => {
    expect(validateFiles(null)).toEqual({ accepted: [], rejected: [] });
    expect(validateFiles(undefined, null)).toEqual({ accepted: [], rejected: [] });
  });
});

describe("trackedFromSummary", () => {
  it("maps document fields into a tracked row", () => {
    const summary = {
      id: "doc-9",
      filename: "scan.pdf",
      status: "processing",
      stage: "ocr",
      progress: 40.6,
      error_code: null,
      error_message: null,
    } as Pick<
      DocumentSummary,
      "id" | "filename" | "status" | "stage" | "progress" | "error_code" | "error_message"
    >;
    expect(trackedFromSummary(summary)).toEqual({
      id: "doc-9",
      filename: "scan.pdf",
      status: "processing",
      stage: "ocr",
      progress: 41,
      error_code: null,
      error_message: null,
    });
  });

  it("forces completed documents to 100% and tolerates missing stage/status", () => {
    const completed = trackedFromSummary({
      id: "doc-2",
      filename: "done.pdf",
      status: "completed",
      stage: "done",
      progress: 60,
      error_code: null,
      error_message: null,
    });
    expect(completed.progress).toBe(100);

    const blank = trackedFromSummary({
      id: "doc-3",
      filename: "blank.pdf",
      status: "",
      stage: "",
      progress: Number.NaN,
      error_code: null,
      error_message: null,
    });
    expect(blank.status).toBe("queued");
    expect(blank.stage).toBe("queued");
    expect(blank.progress).toBe(0);
  });
});

describe("upsertTracked", () => {
  it("appends new items in arrival order", () => {
    const first = tracked({ id: "a", filename: "a.pdf" });
    const second = tracked({ id: "b", filename: "b.pdf" });
    expect(upsertTracked([first], [second]).map((item) => item.id)).toEqual(["a", "b"]);
  });

  it("merges existing items by id without duplicating them", () => {
    const list = [tracked({ id: "a", status: "queued" }), tracked({ id: "b" })];
    const next = upsertTracked(list, [tracked({ id: "a", status: "processing", progress: 50 })]);
    expect(next).toHaveLength(2);
    expect(next[0]).toMatchObject({ id: "a", status: "processing", progress: 50 });
    expect(next[1].id).toBe("b");
  });

  it("accepts a single item and ignores empty input", () => {
    expect(upsertTracked([], tracked({ id: "solo" })).map((i) => i.id)).toEqual(["solo"]);
    expect(upsertTracked([tracked()], []).map((i) => i.id)).toEqual(["doc-1"]);
    expect(upsertTracked([tracked()], null).map((i) => i.id)).toEqual(["doc-1"]);
  });
});

describe("applyProgressEvent", () => {
  it("updates status, stage and progress for a tracked document", () => {
    const state = [tracked()];
    const event: DocumentEventPayload = {
      type: "document.progress",
      document_id: "doc-1",
      status: "processing",
      stage: "extracting_fields",
      progress: 62,
    };
    expect(applyProgressEvent(state, event)[0]).toMatchObject({
      status: "processing",
      stage: "extracting_fields",
      progress: 62,
    });
  });

  it("marks completed events at 100% and failed events with an error code", () => {
    const processing = [tracked({ status: "processing", stage: "validating", progress: 80 })];
    const completed = applyProgressEvent(processing, {
      type: "document.completed",
      document_id: "doc-1",
      status: "completed",
      stage: "done",
      progress: 100,
    });
    expect(completed[0]).toMatchObject({ status: "completed", stage: "done", progress: 100 });

    const failed = applyProgressEvent(processing, {
      type: "document.failed",
      document_id: "doc-1",
      status: "failed",
      stage: "failed",
      progress: 80,
      error_code: "FILE_TOO_LARGE",
    });
    expect(failed[0]).toMatchObject({
      status: "failed",
      stage: "failed",
      error_code: "FILE_TOO_LARGE",
    });
  });

  it("ignores events for unknown documents or without an id", () => {
    const state = [tracked()];
    expect(applyProgressEvent(state, { type: "document.progress", document_id: "other" })).toEqual(
      state,
    );
    expect(applyProgressEvent(state, { type: "document.progress", progress: 10 })).toEqual(state);
    expect(applyProgressEvent(state, null)).toEqual(state);
  });

  it("does not reopen a terminal document or churn when nothing changed", () => {
    const done = [tracked({ status: "completed", stage: "done", progress: 100 })];
    const late = applyProgressEvent(done, {
      type: "document.progress",
      document_id: "doc-1",
      status: "processing",
      stage: "validating",
      progress: 50,
    });
    expect(late[0]).toMatchObject({ status: "completed", progress: 100 });

    const queued = [tracked()];
    const noop = applyProgressEvent(queued, {
      type: "document.progress",
      document_id: "doc-1",
      status: "queued",
      stage: "queued",
      progress: 0,
    });
    expect(noop[0]).toEqual(queued[0]);
  });
});

describe("applyStatusSnapshot", () => {
  it("applies a polled status snapshot", () => {
    const state = [tracked()];
    const snapshot: StatusOut = {
      id: "doc-1",
      status: "processing",
      stage: "ocr",
      progress: 35,
      needs_review: false,
      review_status: "pending",
      error_code: null,
      error_message: null,
      updated_at: "2026-12-23T10:00:00Z",
    };
    expect(applyStatusSnapshot(state, snapshot)[0]).toMatchObject({
      status: "processing",
      stage: "ocr",
      progress: 35,
    });
  });

  it("ignores snapshots for unknown documents and terminal regressions", () => {
    const failed = [tracked({ status: "failed", stage: "failed", error_code: "CORRUPT_FILE" })];
    const snapshot: StatusOut = {
      id: "doc-1",
      status: "queued",
      stage: "queued",
      progress: 0,
      needs_review: false,
      review_status: "pending",
      error_code: null,
      error_message: null,
      updated_at: "2026-12-23T10:00:00Z",
    };
    expect(applyStatusSnapshot(failed, snapshot)[0].status).toBe("failed");
    expect(applyStatusSnapshot(failed, { ...snapshot, id: "someone-else" })[0].status).toBe(
      "failed",
    );
  });
});

describe("reprocess and cleanup helpers", () => {
  it("resets a failed document back to queued", () => {
    const failed = [
      tracked({ status: "failed", stage: "failed", progress: 60, error_code: "CORRUPT_FILE" }),
    ];
    expect(resetTrackedForReprocess(failed, "doc-1")[0]).toMatchObject({
      status: "queued",
      stage: "queued",
      progress: 0,
      error_code: null,
    });
    expect(resetTrackedForReprocess(failed, "missing")[0].status).toBe("failed");
  });

  it("removes a single item or all finished items", () => {
    const list = [
      tracked({ id: "a", status: "processing" }),
      tracked({ id: "b", status: "completed" }),
      tracked({ id: "c", status: "failed" }),
    ];
    expect(removeTracked(list, "a").map((i) => i.id)).toEqual(["b", "c"]);
    expect(clearFinishedTracked(list).map((i) => i.id)).toEqual(["a"]);
  });
});

describe("shouldPoll", () => {
  it("polls pending documents when the stream is down or in demo mode", () => {
    expect(shouldPoll({ status: "queued" }, false, false)).toBe(true);
    expect(shouldPoll({ status: "processing" }, false, false)).toBe(true);
    expect(shouldPoll({ status: "processing" }, true, true)).toBe(true);
    expect(shouldPoll({ status: "queued" }, true, true)).toBe(true);
  });

  it("does not poll when live updates are connected or the item is finished", () => {
    expect(shouldPoll({ status: "processing" }, true, false)).toBe(false);
    expect(shouldPoll({ status: "completed" }, false, true)).toBe(false);
    expect(shouldPoll({ status: "failed" }, false, false)).toBe(false);
    expect(shouldPoll(null, false, true)).toBe(false);
  });
});

describe("failureHint", () => {
  it("explains known error codes in plain language", () => {
    expect(failureHint("FILE_TOO_LARGE")).toContain("upload limit");
    expect(failureHint("file_too_large")).toContain("upload limit");
    expect(failureHint("ENCRYPTED_PDF")).toContain("password");
    expect(failureHint("SOMETHING_NEW")).toContain("Try reprocessing");
    expect(failureHint(null)).toContain("Try reprocessing");
  });
});
