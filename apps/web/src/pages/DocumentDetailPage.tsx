import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CheckCircle2,
  Download,
  ExternalLink,
  GitCompareArrows,
  RefreshCw,
  Trash2,
} from "lucide-react";
import {
  Button,
  Card,
  ConfirmDialog,
  ErrorState,
  PageHeader,
  Select,
  Skeleton,
  StatusBadge,
  TabPanel,
  Tabs,
  tabId,
  useToast,
  type TabItem,
} from "../components/ui";
import { useApi } from "../data/DataContext";
import { IS_DEMO } from "../data/mode";
import { useDocumentEvents } from "../api/sse";
import { errorMessage, isApiError } from "../lib/api-error";
import { DEFAULT_CONFIDENCE_THRESHOLD, docTypeLabel } from "../lib/domain";
import { downloadJson } from "../lib/download";
import { useAssetUrl } from "../lib/useAssetUrl";
import { fmtDurationMs, fmtPercent, pluralize } from "../lib/format";
import type { DocumentDetail, Extraction, Finding } from "../types";
import { ExtractionPanel } from "./document-detail/ExtractionPanel";
import { FailedPanel, ProcessingPanel } from "./document-detail/ProcessingPanel";
import { FindingsPanel } from "./document-detail/FindingsPanel";
import { HistoryPanel } from "./document-detail/HistoryPanel";
import { RawTextPanel } from "./document-detail/RawTextPanel";
import { SourceViewer } from "./document-detail/SourceViewer";
import {
  buildExportPayload,
  clampRecordIndex,
  evidenceForField,
  exportFilename,
  firstEvidencePage,
  recordOptionLabel,
} from "./document-detail/helpers";

const TABS_ID_BASE = "document-detail-tabs";
const DETAIL_TABS = ["extraction", "findings", "history", "text"] as const;
type DetailTab = (typeof DETAIL_TABS)[number];

const POLL_INTERVAL_MS = 1200;

const SECONDARY_LINK_CLASS =
  "inline-flex h-9 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-control bg-surface px-3.5 text-sm font-medium leading-none tracking-[-0.005em] text-text shadow-xs transition-colors duration-150 hover:bg-raised";

interface LiveState {
  status: string;
  stage: string;
  progress: number;
  error_code: string | null;
  error_message: string | null;
}

/**
 * Document detail — the review cockpit: source viewer with evidence bbox
 * overlay on the left; extraction / findings / history / raw text tabs on the
 * right. URL search params (`record`, `page`, `field`, `tab`) mirror the
 * visible state so deep links (e.g. from search or the review queue) land on
 * the right page, tab and highlighted field.
 */
export default function DocumentDetailPage() {
  const { documentId } = useParams<{ documentId: string }>();
  const id = documentId ?? "";
  const api = useApi();
  const originalAsset = useAssetUrl(api, id ? api.documentFileUrl(id) : "");
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { toast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();

  // --- URL-backed state ----------------------------------------------------
  const tabParam = searchParams.get("tab") ?? "";
  const tab: DetailTab = (DETAIL_TABS as readonly string[]).includes(tabParam)
    ? (tabParam as DetailTab)
    : "extraction";
  const rawRecordParam = searchParams.get("record");
  const parsedPage = Number.parseInt(searchParams.get("page") ?? "", 10);
  const requestedPage = Number.isFinite(parsedPage) && parsedPage >= 1 ? parsedPage : 1;
  const fieldParam = searchParams.get("field");
  const activeField = fieldParam && fieldParam.trim() ? fieldParam.trim() : null;

  const updateParams = useCallback(
    (updates: Record<string, string | null>) => {
      setSearchParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          for (const [key, value] of Object.entries(updates)) {
            if (value === null || value === "") next.delete(key);
            else next.set(key, value);
          }
          return next;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );

  // --- Queries -------------------------------------------------------------
  const docQuery = useQuery({
    queryKey: ["document", id],
    queryFn: () => api.getDocument(id),
    enabled: Boolean(id),
  });
  const doc = docQuery.data;

  const pagesQuery = useQuery({
    queryKey: ["document-pages", id],
    queryFn: () => api.getDocumentPages(id),
    enabled: Boolean(id) && doc?.status === "completed",
  });

  const systemQuery = useQuery({
    queryKey: ["system-info"],
    queryFn: () => api.getSystemInfo(),
    staleTime: 5 * 60_000,
  });
  const rawThreshold = systemQuery.data?.validation_thresholds?.low_confidence;
  const threshold =
    typeof rawThreshold === "number" && Number.isFinite(rawThreshold) && rawThreshold > 0 && rawThreshold <= 1
      ? rawThreshold
      : DEFAULT_CONFIDENCE_THRESHOLD;

  // --- Selected record / extraction / findings ------------------------------
  const records = doc?.records ?? [];
  const recordCount = records.length;
  const selectedRecord = clampRecordIndex(rawRecordParam, recordCount);
  const selectedRecordOut = records[selectedRecord] ?? null;
  const extraction: Extraction | null = selectedRecordOut?.extraction ?? doc?.extraction ?? null;
  const findings: Finding[] = selectedRecordOut?.findings ?? doc?.findings ?? [];
  const extractionData = extraction?.data ?? null;
  const evidence = extraction?.evidence ?? null;
  const lineItems = Array.isArray(extractionData?.line_items) ? extractionData.line_items : [];
  const openFindingsCount = findings.filter(
    (finding) => (finding.status ?? "open").toLowerCase() === "open",
  ).length;
  const openBlockingCount = findings.filter(
    (finding) =>
      (finding.status ?? "open").toLowerCase() === "open" && finding.blocks_auto_approval,
  ).length;

  const serverPages = Array.isArray(pagesQuery.data?.pages) ? pagesQuery.data.pages : [];
  const totalPages = Math.max(1, serverPages.length > 0 ? serverPages.length : (doc?.page_count ?? 1));
  const effectivePage = Math.min(Math.max(1, requestedPage), totalPages);

  // --- Live processing status (SSE with polling fallback) -------------------
  const docStatus = doc?.status ?? null;
  const isTerminalDoc = docStatus === "completed" || docStatus === "failed";
  const [live, setLive] = useState<LiveState | null>(null);
  const terminalKeyRef = useRef<string | null>(null);
  const [reprocessOpen, setReprocessOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);

  useEffect(() => {
    setLive(null);
    terminalKeyRef.current = null;
  }, [id]);

  const invalidateTerminal = useCallback(
    (status: string) => {
      if (!id) return;
      const key = `${id}:${status}`;
      if (terminalKeyRef.current === key) return;
      terminalKeyRef.current = key;
      void qc.invalidateQueries({ queryKey: ["document", id] });
      void qc.invalidateQueries({ queryKey: ["document-pages", id] });
      void qc.invalidateQueries({ queryKey: ["document-history", id] });
    },
    [id, qc],
  );

  const sse = useDocumentEvents(
    {
      onEvent: (event) => {
        const nextStatus = typeof event.status === "string" && event.status ? event.status : undefined;
        const nextStage = typeof event.stage === "string" && event.stage ? event.stage : undefined;
        const nextProgress =
          typeof event.progress === "number" && Number.isFinite(event.progress)
            ? event.progress
            : undefined;
        const nextErrorCode = typeof event.error_code === "string" ? event.error_code : undefined;
        const nextErrorMessage =
          typeof event.error_message === "string" ? event.error_message : undefined;
        setLive((previous) => ({
          status: nextStatus ?? previous?.status ?? "processing",
          stage: nextStage ?? previous?.stage ?? "",
          progress: nextProgress ?? previous?.progress ?? 0,
          error_code: nextErrorCode ?? previous?.error_code ?? null,
          error_message: nextErrorMessage ?? previous?.error_message ?? null,
        }));
        if (nextStatus === "completed" || nextStatus === "failed") {
          invalidateTerminal(nextStatus);
        }
      },
    },
    {
      documentId: id,
      enabled: Boolean(id) && !docQuery.isError && !IS_DEMO && !isTerminalDoc,
    },
  );

  // Poll while the document is queued/processing and live events are not flowing
  // (always in demo mode, or when SSE is unavailable). Stops once terminal.
  useEffect(() => {
    if (!id || !doc) return;
    if (doc.status !== "queued" && doc.status !== "processing") return;
    if (!IS_DEMO && sse.connected) return;

    let cancelled = false;
    let timer: number | null = null;

    const tick = async () => {
      try {
        const status = await api.getDocumentStatus(id);
        if (cancelled) return;
        setLive({
          status: status.status,
          stage: status.stage ?? "",
          progress:
            typeof status.progress === "number" && Number.isFinite(status.progress)
              ? status.progress
              : 0,
          error_code: status.error_code ?? null,
          error_message: status.error_message ?? null,
        });
        if (status.status === "completed" || status.status === "failed") {
          invalidateTerminal(status.status);
          return; // terminal — stop polling
        }
      } catch {
        // Transient status-check failure: keep the last known progress and retry.
      }
      if (!cancelled) timer = window.setTimeout(tick, POLL_INTERVAL_MS);
    };

    timer = window.setTimeout(tick, POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [api, id, doc, sse.connected, invalidateTerminal]);

  // Expose E2E hooks on the Tabs primitive's buttons (it has no testid prop).
  useEffect(() => {
    if (!doc || doc.status !== "completed") return;
    for (const key of DETAIL_TABS) {
      const element = document.getElementById(tabId(TABS_ID_BASE, key));
      if (element) element.setAttribute("data-testid", `detail-tab-${key}`);
    }
  }, [doc, tab, openFindingsCount]);

  // --- Mutations -----------------------------------------------------------
  const approveMutation = useMutation({
    mutationFn: () => api.approveDocument(id),
    onSuccess: (result) => {
      qc.setQueryData<DocumentDetail>(["document", id], (previous) =>
        previous
          ? { ...previous, review_status: result.review_status, needs_review: result.needs_review }
          : previous,
      );
      void qc.invalidateQueries({ queryKey: ["document", id] });
      void qc.invalidateQueries({ queryKey: ["document-history", id] });
      void qc.invalidateQueries({ queryKey: ["documents"] });
      void qc.invalidateQueries({ queryKey: ["stats"] });
      const number =
        (extraction?.data.invoice_number ?? "").trim() || doc?.invoice_number || doc?.filename || "invoice";
      toast({ title: `Invoice ${number} approved`, tone: "success" });
    },
    onError: (error) => {
      if (
        isApiError(error) &&
        (error.code === "OPEN_FINDINGS" || (error.status === 409 && /finding/i.test(error.message)))
      ) {
        // Guide the next step: jump to the findings tab to resolve or ignore.
        toast({ title: errorMessage(error), tone: "error" });
        updateParams({ tab: "findings" });
        return;
      }
      toast({ title: "Couldn't approve invoice", description: errorMessage(error), tone: "error" });
    },
  });

  const activateField = useCallback(
    (field: string, options?: { switchPage?: boolean }) => {
      const updates: Record<string, string | null> = { field };
      if (options?.switchPage) {
        const target = firstEvidencePage(evidenceForField(extraction?.evidence, field));
        if (target !== null) updates.page = String(target);
      }
      updateParams(updates);
    },
    [extraction?.evidence, updateParams],
  );

  // --- Early states --------------------------------------------------------
  if (!id) {
    return (
      <div data-testid="document-detail-page">
        <Card>
          <ErrorState
            title="Document not found"
            message="No document was selected. Open a document from the documents list."
            className="pb-4"
          />
          <div className="flex justify-center pb-8">
            <Link to="/documents" className={SECONDARY_LINK_CLASS}>
              Back to documents
            </Link>
          </div>
        </Card>
      </div>
    );
  }

  if (docQuery.isPending) {
    return (
      <div data-testid="document-detail-page" role="status" aria-live="polite" aria-busy="true">
        <div className="mb-6 space-y-2.5">
          <Skeleton className="h-3 w-44" />
          <Skeleton className="h-4 w-56" />
          <Skeleton className="h-8 w-96 max-w-full" />
          <Skeleton className="h-4 w-80 max-w-full" />
        </div>
        <div className="mb-5 flex flex-wrap gap-2">
          <Skeleton className="h-9 w-36 rounded-lg" />
          <Skeleton className="h-9 w-44 rounded-lg" />
          <Skeleton className="h-9 w-36 rounded-lg" />
          <Skeleton className="h-9 w-40 rounded-lg" />
        </div>
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,11fr)_minmax(0,9fr)]">
          <Skeleton className="h-[28rem] w-full rounded-xl" />
          <Skeleton className="h-[28rem] w-full rounded-xl" />
        </div>
        <span className="sr-only">Loading document…</span>
      </div>
    );
  }

  if (docQuery.isError || !doc) {
    const notFound = isApiError(docQuery.error) && docQuery.error.status === 404;
    return (
      <div data-testid="document-detail-page">
        <Card>
          {notFound ? (
            <>
              <ErrorState
                title="Document not found"
                message="This document may have been deleted, or the link may be incorrect."
                className="pb-4"
              />
              <div className="flex justify-center pb-8">
                <Link to="/documents" className={SECONDARY_LINK_CLASS}>
                  Back to documents
                </Link>
              </div>
            </>
          ) : (
            <ErrorState
              title="Couldn't load this document"
              message={errorMessage(docQuery.error)}
              onRetry={() => void docQuery.refetch()}
            />
          )}
        </Card>
      </div>
    );
  }

  // --- Document loaded -----------------------------------------------------
  const displaySupplier =
    (extraction?.data.supplier_name ?? "").trim() || (doc.supplier_name ?? "").trim();
  const displayNumber =
    (extraction?.data.invoice_number ?? "").trim() || (doc.invoice_number ?? "").trim();
  const identity = [displaySupplier, displayNumber].filter(Boolean).join(" · ");
  const title = identity || doc.filename || "Document";
  const docType = extraction?.data.document_type ?? doc.doc_type ?? null;

  const metaParts: string[] = [];
  if (recordCount > 1) metaParts.push(`Record ${selectedRecord + 1} of ${recordCount}`);
  if (doc.sheet_count !== null && doc.sheet_count !== undefined && doc.sheet_count > 0) {
    metaParts.push(pluralize(doc.sheet_count, "sheet"));
  } else if (doc.page_count !== null && doc.page_count !== undefined && doc.page_count > 0) {
    metaParts.push(pluralize(doc.page_count, "page"));
  }
  if (doc.ocr_used) {
    metaParts.push(doc.ocr_pages ? `OCR used on ${pluralize(doc.ocr_pages, "page")}` : "OCR used");
  } else if (doc.has_text_layer) {
    metaParts.push("Text layer");
  }
  if (doc.processing_ms !== null && doc.processing_ms !== undefined) {
    metaParts.push(fmtDurationMs(doc.processing_ms));
  }
  if (doc.quality_score !== null && doc.quality_score !== undefined) {
    metaParts.push(`Quality ${fmtPercent(doc.quality_score)}`);
  }

  const tabItems: TabItem[] = [
    { id: "extraction", label: "Extraction" },
    { id: "findings", label: "Findings", count: openFindingsCount },
    { id: "history", label: "History" },
    { id: "text", label: "Raw text" },
  ];

  function handleTabChange(nextTab: string) {
    updateParams({ tab: nextTab });
  }

  function handlePageChange(nextPage: number) {
    const clamped = Math.min(Math.max(1, Math.trunc(nextPage)), totalPages);
    updateParams({ page: String(clamped) });
  }

  function handleRecordChange(nextIndex: number) {
    updateParams({ record: String(clampRecordIndex(nextIndex, recordCount)), field: null });
  }

  function handleExportJson() {
    if (!doc) return;
    const payload = buildExportPayload(doc, extraction, findings, selectedRecord);
    const filename = exportFilename(extraction?.data.supplier_name ?? doc.supplier_name, doc.filename);
    downloadJson(payload, filename);
  }

  async function handleReprocess() {
    try {
      const result = await api.reprocessDocument(id);
      toast({
        title: "Reprocessing queued",
        description:
          result?.status === "failed"
            ? "The reprocess request was accepted but did not queue. Try again."
            : "Extraction runs again and a new version will be added.",
        tone: "success",
      });
      setReprocessOpen(false);
      terminalKeyRef.current = null;
      setLive(null);
      await qc.invalidateQueries({ queryKey: ["document", id] });
      void qc.invalidateQueries({ queryKey: ["document-pages", id] });
      void qc.invalidateQueries({ queryKey: ["document-history", id] });
    } catch (error) {
      toast({
        title: "Couldn't reprocess document",
        description: errorMessage(error),
        tone: "error",
      });
    }
  }

  async function handleDelete() {
    try {
      await api.deleteDocument(id);
      setDeleteOpen(false);
      const filename = doc?.filename ?? "The document";
      toast({
        title: "Document deleted",
        description: `${filename} and its history were removed.`,
        tone: "success",
      });
      navigate("/documents", { replace: true });
      void qc.invalidateQueries({ queryKey: ["documents"] });
      void qc.invalidateQueries({ queryKey: ["stats"] });
      // Clean up caches after this page has unmounted so the active document
      // query does not refetch a deleted document in the meantime.
      window.setTimeout(() => {
        qc.removeQueries({ queryKey: ["document", id] });
        qc.removeQueries({ queryKey: ["document-pages", id] });
        qc.removeQueries({ queryKey: ["document-history", id] });
        qc.removeQueries({ queryKey: ["document-text", id] });
      }, 0);
    } catch (error) {
      toast({
        title: "Couldn't delete document",
        description: errorMessage(error),
        tone: "error",
      });
    }
  }

  const canApprove =
    doc.status === "completed" &&
    (doc.needs_review || doc.review_status === "pending" || doc.review_status === "in_review");

  const recordSelector =
    recordCount > 1 ? (
      <div className="mb-4 flex flex-wrap items-end gap-x-4 gap-y-2 rounded-xl border border-border bg-surface px-4 py-3">
        <div>
          <label htmlFor="record-selector" className="block text-sm font-medium leading-5 text-text">
            Record
          </label>
          <Select
            id="record-selector"
            data-testid="record-selector"
            wrapperClassName="mt-1.5 w-72 max-w-full"
            value={String(selectedRecord)}
            onChange={(event) => handleRecordChange(Number(event.target.value))}
          >
            {records.map((record, index) => (
              <option key={record.record_index ?? index} value={String(index)}>
                {recordOptionLabel(record, index)}
              </option>
            ))}
          </Select>
        </div>
        <p className="text-xs leading-5 text-muted">
          This document contains {recordCount} records. Choose one to review its extraction and
          findings.
        </p>
      </div>
    ) : null;

  const panelContent =
    tab === "findings" ? (
      <FindingsPanel documentId={id} findings={findings} />
    ) : tab === "history" ? (
      <HistoryPanel documentId={id} />
    ) : tab === "text" ? (
      <RawTextPanel documentId={id} />
    ) : (
      <ExtractionPanel
        key={`${selectedRecord}:${extraction?.version ?? "none"}:${extraction?.created_at ?? ""}`}
        documentId={id}
        recordIndex={selectedRecord}
        extraction={extraction}
        threshold={threshold}
        activeField={activeField}
        onActivateField={activateField}
      />
    );

  return (
    <div data-testid="document-detail-page" className="pb-4">
      <PageHeader
        breadcrumb={
          <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5">
            <Link
              to="/documents"
              className="inline-flex items-center gap-1 font-medium text-muted transition-colors hover:text-text hover:underline"
            >
              <ArrowLeft aria-hidden="true" className="h-3.5 w-3.5" />
              Documents
            </Link>
            <span aria-hidden="true">/</span>
            <span className="truncate text-text" aria-current="page">
              {doc.filename}
            </span>
          </nav>
        }
        eyebrow={
          <span>
            {docTypeLabel(docType)} ·{" "}
            <span className="font-mono normal-case tracking-normal text-muted">{doc.filename}</span>
          </span>
        }
        title={title}
        description={
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
            {metaParts.length > 0 ? <span>{metaParts.join(" · ")}</span> : null}
            <StatusBadge
              status={doc.status}
              reviewStatus={doc.review_status}
              needsReview={doc.needs_review}
              isNearDuplicate={doc.is_near_duplicate}
            />
            {doc.duplicate_of ? (
              <span className="text-xs text-muted">
                Possible duplicate of{" "}
                <Link
                  to={`/documents/${doc.duplicate_of}`}
                  className="font-medium text-accent underline underline-offset-2 hover:decoration-2"
                >
                  {doc.duplicate_of.slice(0, 8)}
                </Link>
              </span>
            ) : null}
          </span>
        }
      />

      {doc.status === "completed" ? (
        <>
          {doc.needs_review && openBlockingCount > 0 ? (
            <section
              role="status"
              aria-labelledby="extraction-complete-title"
              data-testid="extraction-complete-banner"
              className="mb-5 flex items-start gap-3 rounded-xl border border-info/30 bg-info-soft px-4 py-3"
            >
              <CheckCircle2 aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-info-strong" />
              <div className="min-w-0 space-y-0.5">
                <h2
                  id="extraction-complete-title"
                  className="text-sm font-semibold leading-6 text-text"
                >
                  Extraction completed
                </h2>
                <p className="text-sm leading-6 text-text">
                  {openBlockingCount === 1
                    ? "1 validation check needs"
                    : `${openBlockingCount} validation checks need`}{" "}
                  your confirmation before this invoice can be approved. This is not a processing
                  failure: extraction finished and its result is shown on this page.
                </p>
                <p className="text-xs leading-5 text-muted">
                  Review them on the Findings tab: resolve or ignore each check to approve.
                </p>
              </div>
            </section>
          ) : null}

          <div className="mb-5 flex flex-wrap items-center gap-2" data-testid="document-actions">
            {canApprove ? (
              <>
                <Button
                  data-testid="approve-document"
                  aria-describedby={
                    openBlockingCount > 0 ? "approve-blocking-hint" : undefined
                  }
                  onClick={() => approveMutation.mutate()}
                  loading={approveMutation.isPending}
                  loadingLabel="Approving…"
                  leftIcon={<CheckCircle2 />}
                >
                  Approve invoice
                </Button>
                {openBlockingCount > 0 ? (
                  <p
                    id="approve-blocking-hint"
                    className="text-xs leading-5 text-warning-strong"
                  >
                    {openBlockingCount === 1
                      ? "1 finding needs confirmation before you can approve."
                      : `${openBlockingCount} findings need confirmation before you can approve.`}
                  </p>
                ) : null}
              </>
            ) : null}
            <Button
              variant="secondary"
              data-testid="reprocess-document"
              onClick={() => setReprocessOpen(true)}
              leftIcon={<RefreshCw />}
            >
              Reprocess document
            </Button>
            <Button
              variant="secondary"
              data-testid="export-json"
              onClick={handleExportJson}
              leftIcon={<Download />}
            >
              Download JSON
            </Button>
            <a
              href={originalAsset.url}
              target="_blank"
              rel="noopener noreferrer"
              data-testid="open-original"
              className={SECONDARY_LINK_CLASS}
            >
              <ExternalLink aria-hidden="true" className="h-4 w-4" />
              Open original file
            </a>
            <Link
              to={`/reconcile?source=${encodeURIComponent(id)}`}
              data-testid="reconcile-link"
              className={SECONDARY_LINK_CLASS}
            >
              <GitCompareArrows aria-hidden="true" className="h-4 w-4" />
              Reconcile
            </Link>
            <Button
              variant="danger"
              data-testid="delete-document"
              className="ml-auto"
              onClick={() => setDeleteOpen(true)}
              leftIcon={<Trash2 />}
            >
              Delete document
            </Button>
          </div>

          {recordSelector}

          <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,11fr)_minmax(0,9fr)]">
            <div className="min-w-0">
              <SourceViewer
                api={api}
                documentId={id}
                filename={doc.filename}
                extension={doc.extension}
                pages={serverPages}
                page={effectivePage}
                onPageChange={handlePageChange}
                activeField={activeField}
                evidence={evidence}
                lineItems={lineItems}
                currency={extractionData?.currency ?? doc.currency}
                pagesLoading={pagesQuery.isPending}
                pagesError={pagesQuery.isError ? pagesQuery.error : null}
                onRetryPages={() => void pagesQuery.refetch()}
              />
            </div>
            <Card className="min-w-0 overflow-hidden">
              <Tabs
                items={tabItems}
                value={tab}
                onChange={handleTabChange}
                idBase={TABS_ID_BASE}
                ariaLabel="Document sections"
                variant="underline"
                className="px-3 sm:px-4"
              />
              <div className="p-4 sm:p-5">
                <TabPanel id={tab} idBase={TABS_ID_BASE}>
                  <div data-testid={`panel-${tab}`}>{panelContent}</div>
                </TabPanel>
              </div>
            </Card>
          </div>
        </>
      ) : doc.status === "failed" ? (
        <FailedPanel
          filename={doc.filename || "document"}
          errorCode={doc.error_code ?? live?.error_code ?? null}
          errorMessage={doc.error_message ?? live?.error_message ?? null}
          openOriginalUrl={originalAsset.url}
          onReprocess={() => setReprocessOpen(true)}
          onDelete={() => setDeleteOpen(true)}
        />
      ) : (
        <ProcessingPanel
          filename={doc.filename || "document"}
          status={docStatus ?? "queued"}
          stage={live?.stage || doc.stage || ""}
          progress={live?.progress ?? doc.progress ?? 0}
        />
      )}

      <ConfirmDialog
        open={reprocessOpen}
        onClose={() => setReprocessOpen(false)}
        onConfirm={handleReprocess}
        title="Reprocess document?"
        description="Extraction runs again and creates a new version. Earlier versions and corrections stay in history."
        confirmLabel="Reprocess document"
        cancelLabel="Cancel"
        tone="primary"
      />
      <ConfirmDialog
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        onConfirm={handleDelete}
        title={`Delete ${doc.filename}?`}
        description="This removes the document, its extraction versions, findings and audit history."
        confirmLabel="Delete document"
        cancelLabel="Keep document"
        tone="danger"
      />
    </div>
  );
}
