/**
 * Pure helpers for the Upload page: client-side file validation, tracked
 * queue state transitions and polling rules. No React, no fetching.
 */
import type { DocumentSummary, StatusOut, UploadLimits } from "../../types";
import type { DocumentEventPayload } from "../../api/sse";
import { isDocumentProcessing } from "../../lib/domain";

export const ALLOWED_EXTENSIONS = [
  "pdf",
  "png",
  "jpg",
  "jpeg",
  "tif",
  "tiff",
  "xlsx",
  "xls",
  "csv",
] as const;

/** Value for the file input's accept attribute. */
export const ACCEPT_ATTRIBUTE = ".pdf,.png,.jpg,.jpeg,.tif,.tiff,.xlsx,.xls,.csv";

export const DEFAULT_MAX_UPLOAD_MB = 100;
export const POLL_INTERVAL_MS = 1300;

export const SUPPORTED_FORMATS_COPY = "PDF, PNG/JPG/TIFF, XLSX, XLS or CSV";

// ---------------------------------------------------------------------------
// File validation
// ---------------------------------------------------------------------------

export interface FileLike {
  name: string;
  size: number;
}

export interface RejectedFile {
  name: string;
  /** What's wrong + how to fix it (RESEARCH.md §4). */
  reason: string;
}

export interface ValidationResult<T extends FileLike> {
  accepted: T[];
  rejected: RejectedFile[];
}

/** Lowercased extension without the dot, or "" when the name has none. */
export function fileExtension(filename: string): string {
  const name = (filename ?? "").trim();
  const slash = Math.max(name.lastIndexOf("/"), name.lastIndexOf("\\"));
  const base = slash >= 0 ? name.slice(slash + 1) : name;
  const dot = base.lastIndexOf(".");
  if (dot <= 0 || dot === base.length - 1) return "";
  return base.slice(dot + 1).toLowerCase();
}

export function isAllowedExtension(filename: string): boolean {
  const ext = fileExtension(filename);
  return (ALLOWED_EXTENSIONS as readonly string[]).includes(ext);
}

function resolveMaxUploadMb(
  limits: Pick<UploadLimits, "max_upload_mb"> | { max_upload_mb?: number | null } | null | undefined,
): number {
  const value = limits?.max_upload_mb;
  if (typeof value === "number" && Number.isFinite(value) && value > 0) return value;
  return DEFAULT_MAX_UPLOAD_MB;
}

/**
 * Check every selected file before queueing it: allowed extension, non-empty
 * and within the configured size limit. Valid files are kept; invalid ones
 * come back with a plain reason.
 */
export function validateFiles<T extends FileLike>(
  files: readonly T[] | null | undefined,
  limits?: Pick<UploadLimits, "max_upload_mb"> | { max_upload_mb?: number | null } | null,
): ValidationResult<T> {
  const maxMb = resolveMaxUploadMb(limits);
  const maxBytes = maxMb * 1024 * 1024;
  const accepted: T[] = [];
  const rejected: RejectedFile[] = [];

  for (const file of files ?? []) {
    const name = file.name?.trim() || "Untitled file";
    const ext = fileExtension(name);
    if (!ext) {
      rejected.push({
        name,
        reason: `The file has no extension. Upload a ${SUPPORTED_FORMATS_COPY} file.`,
      });
      continue;
    }
    if (!(ALLOWED_EXTENSIONS as readonly string[]).includes(ext)) {
      rejected.push({
        name,
        reason: `Unsupported file type (.${ext}). Upload a ${SUPPORTED_FORMATS_COPY} file.`,
      });
      continue;
    }
    if (!Number.isFinite(file.size) || file.size <= 0) {
      rejected.push({
        name,
        reason: "The file is empty (0 bytes). Choose a file that contains data.",
      });
      continue;
    }
    if (file.size > maxBytes) {
      rejected.push({
        name,
        reason: `Larger than the ${maxMb} MB limit. Reduce its size or split it into smaller files.`,
      });
      continue;
    }
    accepted.push(file);
  }

  return { accepted, rejected };
}

// ---------------------------------------------------------------------------
// Tracked processing queue
// ---------------------------------------------------------------------------

export interface TrackedDocument {
  id: string;
  filename: string;
  status: string;
  stage: string;
  progress: number;
  error_code: string | null;
  error_message: string | null;
}

export function clampProgress(value: number | null | undefined): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(100, Math.round(value)));
}

export function isTerminalStatus(status: string | null | undefined): boolean {
  return status === "completed" || status === "failed";
}

export function trackedFromSummary(
  doc: Pick<
    DocumentSummary,
    "id" | "filename" | "status" | "stage" | "progress" | "error_code" | "error_message"
  >,
): TrackedDocument {
  return {
    id: doc.id,
    filename: doc.filename,
    status: doc.status || "queued",
    stage: doc.stage || "queued",
    progress: doc.status === "completed" ? 100 : clampProgress(doc.progress),
    error_code: doc.error_code ?? null,
    error_message: doc.error_message ?? null,
  };
}

/** Insert or merge tracked documents by id, preserving existing order. */
export function upsertTracked<T extends { id: string }>(
  state: readonly T[],
  incoming: T | readonly T[] | null | undefined,
): T[] {
  const items = incoming ? (Array.isArray(incoming) ? incoming : [incoming as T]) : [];
  if (items.length === 0) return [...state];
  const map = new Map<string, T>();
  for (const item of state) map.set(item.id, item);
  let changed = false;
  for (const item of items) {
    const previous = map.get(item.id);
    if (previous) {
      map.set(item.id, { ...previous, ...item });
    } else {
      map.set(item.id, item);
    }
    changed = true;
  }
  return changed ? Array.from(map.values()) : [...state];
}

function applyDocumentUpdate(
  state: readonly TrackedDocument[],
  id: string,
  update: Partial<Omit<TrackedDocument, "id" | "filename">>,
): TrackedDocument[] {
  const index = state.findIndex((item) => item.id === id);
  if (index === -1) return [...state];
  const current = state[index];
  // Terminal states are final until the user explicitly reprocesses.
  if (isTerminalStatus(current.status)) return [...state];
  const nextStatus = update.status ?? current.status;
  const nextStage = update.stage ?? current.stage;
  const nextProgress =
    nextStatus === "completed"
      ? 100
      : update.progress !== undefined
        ? clampProgress(update.progress)
        : current.progress;
  const nextErrorCode =
    update.error_code !== undefined
      ? update.error_code
      : nextStatus === "failed"
        ? current.error_code
        : null;
  const nextErrorMessage =
    update.error_message !== undefined ? update.error_message : current.error_message;
  if (
    nextStatus === current.status &&
    nextStage === current.stage &&
    nextProgress === current.progress &&
    nextErrorCode === current.error_code &&
    nextErrorMessage === current.error_message
  ) {
    return [...state];
  }
  const next: TrackedDocument = {
    ...current,
    status: nextStatus,
    stage: nextStage,
    progress: nextProgress,
    error_code: nextErrorCode,
    error_message: nextErrorMessage,
  };
  const copy = state.slice();
  copy[index] = next;
  return copy;
}

/**
 * Apply a live `document.progress` / `document.completed` / `document.failed`
 * event to the tracked queue. Unknown documents are ignored.
 */
export function applyProgressEvent(
  state: readonly TrackedDocument[],
  event: DocumentEventPayload | null | undefined,
): TrackedDocument[] {
  if (!event || typeof event.document_id !== "string" || !event.document_id) {
    return [...state];
  }
  const id = event.document_id;
  const current = state.find((item) => item.id === id);
  if (!current) return [...state];

  let status = typeof event.status === "string" && event.status ? event.status : undefined;
  let stage = typeof event.stage === "string" && event.stage ? event.stage : undefined;
  if (event.type === "document.completed" || event.type === "document.failed") {
    const terminal = event.type === "document.completed" ? "completed" : "failed";
    if (!status) status = terminal;
    if (!stage) stage = terminal === "completed" ? "done" : "failed";
  }
  if (!status && !stage && typeof event.progress !== "number") {
    return [...state];
  }

  const update: Partial<Omit<TrackedDocument, "id" | "filename">> = {};
  if (status) update.status = status;
  if (stage) update.stage = stage;
  if (typeof event.progress === "number" && Number.isFinite(event.progress)) {
    update.progress = event.progress;
  }
  if (typeof event.error_code === "string") {
    update.error_code = event.error_code || null;
  } else if (status === "failed" && event.type === "document.failed") {
    update.error_code = current.error_code;
  }
  if (status && status !== "failed") update.error_code = update.error_code ?? null;
  return applyDocumentUpdate(state, id, update);
}

/** Apply a status snapshot fetched from `getDocumentStatus`. */
export function applyStatusSnapshot(
  state: readonly TrackedDocument[],
  snapshot: Pick<
    StatusOut,
    "id" | "status" | "stage" | "progress" | "error_code" | "error_message"
  >,
): TrackedDocument[] {
  return applyDocumentUpdate(state, snapshot.id, {
    status: snapshot.status,
    stage: snapshot.stage,
    progress: snapshot.progress,
    error_code: snapshot.error_code ?? null,
    error_message: snapshot.error_message ?? null,
  });
}

/** Reset a failed document to its starting state after a reprocess request. */
export function resetTrackedForReprocess(
  state: readonly TrackedDocument[],
  id: string,
): TrackedDocument[] {
  const index = state.findIndex((item) => item.id === id);
  if (index === -1) return [...state];
  const copy = state.slice();
  copy[index] = {
    ...state[index],
    status: "queued",
    stage: "queued",
    progress: 0,
    error_code: null,
    error_message: null,
  };
  return copy;
}

export function removeTracked(state: readonly TrackedDocument[], id: string): TrackedDocument[] {
  return state.filter((item) => item.id !== id);
}

export function clearFinishedTracked(state: readonly TrackedDocument[]): TrackedDocument[] {
  return state.filter((item) => !isTerminalStatus(item.status));
}

/**
 * Poll the status endpoint when a document is still in flight and live
 * updates are unavailable: always in demo mode, or when the stream is down.
 */
export function shouldPoll(
  item: Pick<TrackedDocument, "status"> | null | undefined,
  sseConnected: boolean,
  isDemo: boolean,
): boolean {
  if (!item || !isDocumentProcessing(item.status)) return false;
  return isDemo || !sseConnected;
}

// ---------------------------------------------------------------------------
// Failure copy
// ---------------------------------------------------------------------------

const FAILURE_HINTS: Readonly<Record<string, string>> = {
  FILE_TOO_LARGE: "The file is larger than the upload limit. Reduce its size, then upload it again.",
  IMAGE_TOO_LARGE: "The image has too many pixels. Resize it and upload it again.",
  CORRUPT_FILE: "The file appears damaged or unreadable. Export it again and re-upload.",
  ENCRYPTED_PDF: "The PDF is password-protected. Remove the password and upload it again.",
  NO_TEXT_FOUND: "No readable text was found. Check the scan quality and reprocess the document.",
  NO_EXTRACTION: "No fields could be read. Check the scan quality and reprocess the document.",
  UNREADABLE_PAGES: "One or more pages could not be read. Check the scan quality and reprocess.",
  SHEET_LIMIT: "The spreadsheet has too many sheets. Split it and upload each part.",
  LLM_ERROR: "Field extraction didn't finish. Try reprocessing the document.",
  LLM_UNAVAILABLE: "Field extraction didn't finish. Try reprocessing the document.",
};

const DEFAULT_FAILURE_HINT =
  "Processing didn't finish. Try reprocessing the document; if it fails again, open the document for details.";

export function failureHint(errorCode: string | null | undefined): string {
  if (!errorCode) return DEFAULT_FAILURE_HINT;
  return FAILURE_HINTS[errorCode.toUpperCase()] ?? DEFAULT_FAILURE_HINT;
}
