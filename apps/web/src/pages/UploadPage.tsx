import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowRight,
  FileText,
  Info,
  UploadCloud,
  X,
} from "lucide-react";
import {
  Button,
  Card,
  CardContent,
  CardHeader,
  Field,
  Input,
  PageHeader,
  useToast,
} from "../components/ui";
import { useApi } from "../data/DataContext";
import { IS_DEMO } from "../data/mode";
import { useDocumentEvents, type DocumentEventPayload } from "../api/sse";
import { ApiError, errorMessage } from "../lib/api-error";
import { documentStatusLabel, stageLabel } from "../lib/domain";
import { fmtBytes, pluralize } from "../lib/format";
import type { DocumentSummary } from "../types";
import { UploadDropzone } from "./upload/UploadDropzone";
import { UploadQueue } from "./upload/UploadQueue";
import {
  applyProgressEvent,
  applyStatusSnapshot,
  clearFinishedTracked,
  DEFAULT_MAX_UPLOAD_MB,
  isTerminalStatus,
  POLL_INTERVAL_MS,
  resetTrackedForReprocess,
  shouldPoll,
  trackedFromSummary,
  upsertTracked,
  validateFiles,
  type RejectedFile,
  type TrackedDocument,
} from "./upload/helpers";

interface ReadyFile {
  id: string;
  file: File;
}

const NEXT_STEPS = [
  {
    title: "Upload",
    description: "Files are stored locally and queued for processing.",
  },
  {
    title: "Extract fields",
    description: "Fields are read with a confidence level and linked to source regions.",
  },
  {
    title: "Validate and review findings",
    description:
      "Rules check totals, dates and duplicates; anything unsure lands in the review queue.",
  },
] as const;

function fileDedupeKey(file: File): string {
  return `${file.name}:${file.size}:${file.lastModified}`;
}

export default function UploadPage() {
  const api = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const systemInfoQuery = useQuery({
    queryKey: ["system-info"],
    queryFn: () => api.getSystemInfo(),
  });
  const maxUploadMb = systemInfoQuery.data?.upload_limits?.max_upload_mb ?? DEFAULT_MAX_UPLOAD_MB;

  const [ready, setReady] = useState<ReadyFile[]>([]);
  const nextFileId = useRef(1);
  const [rejected, setRejected] = useState<RejectedFile[]>([]);
  const [batchName, setBatchName] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [tracked, setTracked] = useState<TrackedDocument[]>([]);
  const [duplicates, setDuplicates] = useState<DocumentSummary[]>([]);
  const [reprocessingIds, setReprocessingIds] = useState<ReadonlySet<string>>(
    () => new Set<string>(),
  );
  const [announcement, setAnnouncement] = useState("");

  const invalidateLibrary = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["documents"] });
    void queryClient.invalidateQueries({ queryKey: ["stats"] });
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
  }, [queryClient]);

  // Demo reset restores the snapshot; drop every local, snapshot-derived item
  // (selection, tracked queue, duplicates) and ignore any in-flight upload.
  const resetGenerationRef = useRef(0);
  useEffect(() => {
    const handleDemoReset = () => {
      resetGenerationRef.current += 1;
      setReady([]);
      setRejected([]);
      setBatchName("");
      setUploadError(null);
      setTracked([]);
      setDuplicates([]);
      setReprocessingIds(new Set<string>());
      setAnnouncement("");
    };
    window.addEventListener("ledgerlens:demo-reset", handleDemoReset);
    return () => window.removeEventListener("ledgerlens:demo-reset", handleDemoReset);
  }, []);

  // -------------------------------------------------------------------------
  // Selection
  // -------------------------------------------------------------------------

  const handleFiles = useCallback(
    (incoming: File[]) => {
      if (incoming.length === 0) return;
      const result = validateFiles(incoming, { max_upload_mb: maxUploadMb });
      setRejected(result.rejected);
      if (result.accepted.length === 0) return;
      setReady((previous) => {
        const seen = new Set(previous.map((item) => fileDedupeKey(item.file)));
        const next = [...previous];
        for (const file of result.accepted) {
          const key = fileDedupeKey(file);
          if (seen.has(key)) continue;
          seen.add(key);
          next.push({ id: `file-${nextFileId.current++}`, file });
        }
        return next;
      });
    },
    [maxUploadMb],
  );

  const removeReady = useCallback((id: string) => {
    setReady((previous) => previous.filter((item) => item.id !== id));
  }, []);

  // -------------------------------------------------------------------------
  // Upload
  // -------------------------------------------------------------------------

  const handleUpload = async () => {
    if (uploading || ready.length === 0) return;
    const batchValue = batchName;
    const trimmedBatch = batchValue.trim();
    const uploadingIds = new Set(ready.map((item) => item.id));
    const files = ready.map((item) => item.file);
    const generation = resetGenerationRef.current;

    setUploading(true);
    setUploadError(null);
    try {
      const response = await api.uploadDocuments(files, trimmedBatch || undefined);
      if (generation !== resetGenerationRef.current) return;
      const uploaded: TrackedDocument[] = response.documents.map(trackedFromSummary);
      if (uploaded.length > 0) {
        setTracked((previous) => upsertTracked(previous, uploaded));
      }
      if (response.duplicates.length > 0) {
        setDuplicates((previous) => {
          const seen = new Set(previous.map((doc) => doc.id));
          const additions = response.duplicates.filter((doc) => !seen.has(doc.id));
          return additions.length > 0 ? [...previous, ...additions] : previous;
        });
      }
      // Only remove the files that were part of this request; anything added
      // while the upload was in flight stays in the list.
      setReady((previous) => previous.filter((item) => !uploadingIds.has(item.id)));
      setBatchName((current) => (current === batchValue ? "" : current));
      setRejected([]);

      const uploadedCount = response.documents.length;
      const duplicateCount = response.duplicates.length;
      if (uploadedCount > 0) {
        toast({
          tone: "success",
          title: `${pluralize(uploadedCount, "document")} queued for processing`,
          description:
            duplicateCount > 0
              ? `${pluralize(duplicateCount, "document")} already in your library.`
              : undefined,
        });
        setAnnouncement(`${pluralize(uploadedCount, "document")} queued for processing.`);
      } else if (duplicateCount > 0) {
        toast({
          tone: "info",
          title: "Already in your library",
          description: `${pluralize(duplicateCount, "document")} already ingested — using the existing record.`,
        });
        setAnnouncement(`${pluralize(duplicateCount, "document")} already in your library.`);
      }
      invalidateLibrary();
    } catch (error) {
      const message = errorMessage(error);
      setUploadError(message);
      toast({ tone: "error", title: "Upload failed", description: message });
    } finally {
      setUploading(false);
    }
  };

  // -------------------------------------------------------------------------
  // Live updates: event stream + polling fallback
  // -------------------------------------------------------------------------

  const handleEvent = useCallback((event: DocumentEventPayload) => {
    setTracked((previous) => applyProgressEvent(previous, event));
  }, []);

  const hasPending = tracked.some((item) => !isTerminalStatus(item.status));
  const sseEnabled = hasPending && !IS_DEMO;
  const { connected: sseConnected, error: sseError } = useDocumentEvents(
    { onEvent: handleEvent },
    { enabled: sseEnabled },
  );

  const trackedRef = useRef(tracked);
  trackedRef.current = tracked;
  const sseConnectedRef = useRef(sseConnected);
  sseConnectedRef.current = sseConnected;
  const inFlightRef = useRef<Set<string>>(new Set());
  const hasPollable = tracked.some((item) => shouldPoll(item, sseConnected, IS_DEMO));

  useEffect(() => {
    if (!hasPollable) return;
    let cancelled = false;
    const tick = async () => {
      if (cancelled) return;
      const ids = trackedRef.current
        .filter((item) => shouldPoll(item, sseConnectedRef.current, IS_DEMO))
        .map((item) => item.id);
      await Promise.all(
        ids.map(async (id) => {
          if (inFlightRef.current.has(id)) return;
          inFlightRef.current.add(id);
          try {
            const snapshot = await api.getDocumentStatus(id);
            if (cancelled) return;
            setTracked((previous) => applyStatusSnapshot(previous, snapshot));
          } catch {
            // Status checks are best-effort; the next tick retries.
          } finally {
            inFlightRef.current.delete(id);
          }
        }),
      );
    };
    void tick();
    const timer = window.setInterval(() => {
      void tick();
    }, POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [api, hasPollable]);

  // Announce status/stage transitions (not every progress tick) to AT.
  const snapshotsRef = useRef<Map<string, { status: string; stage: string }>>(new Map());
  useEffect(() => {
    const snapshots = snapshotsRef.current;
    const present = new Set<string>();
    const messages: string[] = [];
    for (const item of tracked) {
      present.add(item.id);
      const previous = snapshots.get(item.id);
      if (!previous) {
        snapshots.set(item.id, { status: item.status, stage: item.stage });
        continue;
      }
      if (previous.status === item.status && previous.stage === item.stage) continue;
      const wasTerminal = isTerminalStatus(previous.status);
      snapshots.set(item.id, { status: item.status, stage: item.stage });
      if (item.status === "completed" && !wasTerminal) {
        messages.push(`${item.filename} completed`);
      } else if (item.status === "failed" && !wasTerminal) {
        messages.push(
          `${item.filename} failed${item.error_code ? `: ${item.error_code}` : ""}`,
        );
      } else if (previous.status !== item.status) {
        messages.push(`${item.filename} is ${documentStatusLabel(item.status).toLowerCase()}`);
      } else {
        messages.push(`${item.filename}: ${stageLabel(item.stage)}`);
      }
    }
    for (const key of Array.from(snapshots.keys())) {
      if (!present.has(key)) snapshots.delete(key);
    }
    if (messages.length > 0) setAnnouncement(messages.join(". "));
  }, [tracked]);

  // Refresh dashboard/document lists once a tracked document reaches a terminal state.
  const terminalSeenRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    const seen = terminalSeenRef.current;
    const present = new Set<string>();
    let shouldInvalidate = false;
    for (const item of tracked) {
      present.add(item.id);
      if (isTerminalStatus(item.status)) {
        if (!seen.has(item.id)) {
          seen.add(item.id);
          shouldInvalidate = true;
        }
      } else {
        seen.delete(item.id);
      }
    }
    for (const key of Array.from(seen)) {
      if (!present.has(key)) seen.delete(key);
    }
    if (shouldInvalidate) invalidateLibrary();
  }, [tracked, invalidateLibrary]);

  // -------------------------------------------------------------------------
  // Queue actions
  // -------------------------------------------------------------------------

  const handleReprocess = useCallback(
    async (id: string) => {
      if (reprocessingIds.has(id)) return;
      setReprocessingIds((previous) => {
        const next = new Set(previous);
        next.add(id);
        return next;
      });
      try {
        await api.reprocessDocument(id);
        terminalSeenRef.current.delete(id);
        setTracked((previous) => resetTrackedForReprocess(previous, id));
        setAnnouncement("Reprocessing started.");
        toast({
          tone: "info",
          title: "Reprocessing started",
          description: "The document was queued again.",
        });
        invalidateLibrary();
      } catch (error) {
        const message = errorMessage(error);
        if (error instanceof ApiError && error.status === 409) {
          toast({ tone: "error", title: "Document is already processing", description: message });
        } else {
          toast({ tone: "error", title: "Couldn't reprocess document", description: message });
        }
      } finally {
        setReprocessingIds((previous) => {
          const next = new Set(previous);
          next.delete(id);
          return next;
        });
      }
    },
    [api, invalidateLibrary, reprocessingIds, toast],
  );

  const handleClearFinished = useCallback(() => {
    setTracked((previous) => clearFinishedTracked(previous));
  }, []);

  const description = `PDF, PNG/JPG/TIFF, XLSX, XLS and CSV — processed locally. Up to ${maxUploadMb} MB per file.`;

  return (
    <div data-testid="upload-page">
      <PageHeader
        title="Upload documents"
        description={description}
        actions={
          <Link
            to="/documents"
            className="inline-flex min-h-6 items-center gap-1 text-sm font-medium text-accent underline-offset-4 hover:underline"
          >
            View documents
            <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
          </Link>
        }
      />

      <div aria-live="polite" aria-atomic="true" role="status" className="sr-only">
        {announcement}
      </div>

      <div className="space-y-6">
        {IS_DEMO ? (
          <p
            role="note"
            className="flex items-center gap-2 rounded-lg border border-border bg-info-soft px-3 py-2 text-xs text-info-strong"
          >
            <Info aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
            Snapshot demo — uploads are simulated in your browser.
          </p>
        ) : null}

        <Card>
          <CardHeader
            title="Choose files"
            description="Add files to the list, then start the upload when you are ready."
            icon={<UploadCloud />}
          />
          <CardContent className="space-y-5">
            <UploadDropzone maxUploadMb={maxUploadMb} onFiles={handleFiles} />

            {rejected.length > 0 ? (
              <div
                role="alert"
                className="rounded-lg border border-danger/30 bg-danger-soft px-4 py-3 text-sm text-danger-strong"
              >
                <p className="flex items-center gap-2 font-medium">
                  <AlertCircle aria-hidden="true" className="h-4 w-4 shrink-0" />
                  Some files weren&apos;t added
                </p>
                <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm">
                  {rejected.map((item, index) => (
                    <li key={`${item.name}-${index}`}>
                      <span className="break-all font-medium">{item.name}</span> — {item.reason}
                    </li>
                  ))}
                </ul>
                <button
                  type="button"
                  onClick={() => setRejected([])}
                  className="mt-2 inline-flex min-h-6 items-center rounded text-xs font-medium underline underline-offset-4 focus-ring"
                >
                  Dismiss
                </button>
              </div>
            ) : null}

            {ready.length > 0 ? (
              <div>
                <h2 className="text-sm font-semibold text-text">
                  Ready to upload ({ready.length})
                </h2>
                <ul className="mt-2 divide-y divide-border overflow-hidden rounded-lg border border-border">
                  {ready.map((item) => (
                    <li key={item.id} className="flex items-center gap-3 px-3 py-2">
                      <FileText aria-hidden="true" className="h-4 w-4 shrink-0 text-muted" />
                      <span
                        className="min-w-0 flex-1 truncate text-sm text-text"
                        title={item.file.name}
                      >
                        {item.file.name}
                      </span>
                      <span className="shrink-0 text-xs tabular text-muted">
                        {fmtBytes(item.file.size)}
                      </span>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="shrink-0"
                        aria-label={`Remove ${item.file.name}`}
                        title={`Remove ${item.file.name}`}
                        leftIcon={<X />}
                        onClick={() => removeReady(item.id)}
                      />
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {uploadError ? (
              <div
                role="alert"
                className="rounded-lg border border-danger/30 bg-danger-soft px-4 py-3 text-sm text-danger-strong"
              >
                <p className="flex items-center gap-2 font-medium">
                  <AlertCircle aria-hidden="true" className="h-4 w-4 shrink-0" />
                  Upload failed
                </p>
                <p className="mt-1">{uploadError}</p>
                {ready.length > 0 ? (
                  <p className="mt-1 text-xs">
                    Your selected files are still here. Try again when you are ready.
                  </p>
                ) : null}
              </div>
            ) : null}

            <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
              <Field
                id="batch-name"
                label="Batch name (optional)"
                hint="Group related documents; an existing batch with the same name is reused."
              >
                <Input
                  data-testid="batch-name-input"
                  value={batchName}
                  onChange={(event) => setBatchName(event.target.value)}
                  placeholder="e.g. March supplier invoices"
                  maxLength={120}
                />
              </Field>
              <div className="sm:pb-0.5">
                <Button
                  data-testid="upload-submit"
                  loading={uploading}
                  loadingLabel="Uploading…"
                  disabled={ready.length === 0}
                  leftIcon={<UploadCloud />}
                  onClick={() => {
                    void handleUpload();
                  }}
                >
                  {ready.length > 0
                    ? `Upload ${ready.length} ${ready.length === 1 ? "document" : "documents"}`
                    : "Upload documents"}
                </Button>
                {ready.length === 0 ? (
                  <p className="mt-1.5 text-xs text-muted">Add at least one file to upload.</p>
                ) : null}
              </div>
            </div>
          </CardContent>
        </Card>

        {sseError && hasPending ? (
          <p role="status" className="text-xs text-muted">
            Live updates are unavailable — checking progress directly instead.
          </p>
        ) : null}

        <UploadQueue
          items={tracked}
          reprocessingIds={reprocessingIds}
          onReprocess={(id) => {
            void handleReprocess(id);
          }}
          onClearFinished={handleClearFinished}
        />

        {duplicates.length > 0 ? (
          <Card data-testid="upload-duplicates">
            <CardHeader
              title="Already in your library"
              description="These files match documents you already uploaded, so the existing record is reused."
            />
            <CardContent className="p-0">
              <ul className="divide-y divide-border">
                {duplicates.map((doc) => (
                  <li
                    key={doc.id}
                    className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 py-3"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-text" title={doc.filename}>
                        {doc.filename}
                      </p>
                      <p className="text-xs text-muted">
                        Already ingested — using the existing document.
                      </p>
                    </div>
                    <Link
                      to={`/documents/${doc.id}`}
                      className="inline-flex min-h-6 shrink-0 items-center gap-1 text-sm font-medium text-accent underline-offset-4 hover:underline"
                    >
                      Open document
                      <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                    </Link>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ) : null}

        <Card>
          <CardHeader title="What happens next" />
          <CardContent>
            <ol className="grid gap-4 sm:grid-cols-3">
              {NEXT_STEPS.map((step, index) => (
                <li key={step.title} className="flex gap-3">
                  <span
                    aria-hidden="true"
                    className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent-strong"
                  >
                    {index + 1}
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-text">{step.title}</p>
                    <p className="mt-0.5 text-xs leading-5 text-muted">{step.description}</p>
                  </div>
                </li>
              ))}
            </ol>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
