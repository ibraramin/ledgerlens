import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, ClipboardCheck, ExternalLink, Eye } from "lucide-react";
import {
  Badge,
  Button,
  ConfidenceChip,
  Dialog,
  EmptyState,
  ErrorState,
  Field,
  PageHeader,
  Select,
  SeverityBadge,
  Skeleton,
  StatusBadge,
  cn,
  useToast,
} from "../components/ui";
import { useApi } from "../data/DataContext";
import { useAssetUrl } from "../lib/useAssetUrl";
import { errorMessage, isApiError } from "../lib/api-error";
import { ruleLabel } from "../lib/domain";
import { fmtDate, fmtMoney } from "../lib/format";
import type { DocumentDetail, DocumentList, DocumentSummary } from "../types";
import { DOCUMENT_TYPE_OPTIONS } from "./documents/helpers";
import {
  QUEUE_SHORTCUTS,
  QUEUE_SHORTCUTS_NOTE,
  buildReviewQueueParams,
  confidenceScore,
  findingComparison,
  nextRowIndex,
  nextSelectedAfterRemoval,
  reviewReason,
  shouldHandleQueueShortcut,
  sortOpenFindings,
  summarizeFindings,
} from "./review/helpers";

const PRIMARY_LINK_CLASS =
  "inline-flex h-9 items-center justify-center gap-2 rounded-lg bg-accent px-3.5 text-sm font-medium text-accent-fg shadow-xs transition-colors hover:bg-accent-hover no-underline";
const SECONDARY_LINK_CLASS =
  "inline-flex h-9 items-center justify-center gap-2 rounded-lg border border-control bg-surface px-3.5 text-sm font-medium text-text shadow-xs transition-colors hover:bg-raised no-underline";

const EMPTY_ITEMS: DocumentSummary[] = [];
const LISTBOX_ID = "review-queue-listbox";

interface PreviewFieldProps {
  label: string;
  value: string;
  confidence?: number | null;
  numeric?: boolean;
}

function PreviewField({ label, value, confidence = null, numeric = false }: PreviewFieldProps) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-medium text-muted">{label}</dt>
      <dd className="mt-0.5 flex flex-wrap items-center gap-1.5">
        <span className={cn("break-words text-sm font-medium text-text", numeric && "tabular")}>
          {value}
        </span>
        {confidence !== null ? <ConfidenceChip score={confidence} /> : null}
      </dd>
    </div>
  );
}

function detailFields(detail: DocumentDetail) {
  const data = detail.extraction?.data ?? null;
  return {
    supplier: (detail.supplier_name ?? data?.supplier_name ?? "").trim() || null,
    invoiceNumber: (detail.invoice_number ?? data?.invoice_number ?? "").trim() || null,
    invoiceDate: detail.invoice_date ?? data?.invoice_date ?? null,
    total: detail.total ?? data?.total ?? null,
    currency: detail.currency ?? data?.currency ?? null,
  };
}

/**
 * Review queue (Plan 5): split queue list + preview for completed documents
 * needing a person. The queue is a composite listbox with focus-scoped
 * j/k/Enter/a/? shortcuts; approving calls the API and advances to the next row.
 */
export default function ReviewQueuePage() {
  const api = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const navigate = useNavigate();

  const [docType, setDocType] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [approving, setApproving] = useState(false);
  const rowRefs = useRef(new Map<string, HTMLDivElement>());
  const focusSelectedRef = useRef(false);

  const queueParams = useMemo(() => buildReviewQueueParams(docType), [docType]);
  const queueQuery = useQuery({
    queryKey: ["documents", queueParams],
    queryFn: () => api.listDocuments(queueParams),
  });
  const items = queueQuery.data?.items ?? EMPTY_ITEMS;

  // Keep the selection valid as the queue loads/changes: pick the first row,
  // never steal focus (state only).
  useEffect(() => {
    if (!queueQuery.data) return;
    const list = queueQuery.data.items;
    if (list.length === 0) {
      setSelectedId(null);
      return;
    }
    setSelectedId((current) =>
      current && list.some((item) => item.id === current) ? current : list[0].id,
    );
  }, [queueQuery.data]);

  const selectedIndex = selectedId ? items.findIndex((item) => item.id === selectedId) : -1;
  const selectedDoc = selectedIndex >= 0 ? items[selectedIndex] : null;

  const detailQuery = useQuery({
    queryKey: ["document", selectedId],
    queryFn: () => api.getDocument(selectedId as string),
    enabled: Boolean(selectedId),
  });

  const pagesQuery = useQuery({
    queryKey: ["document-pages", selectedId],
    queryFn: () => api.getDocumentPages(selectedId as string),
    enabled: Boolean(selectedId),
  });
  const [previewImageFailed, setPreviewImageFailed] = useState(false);
  const previewDetail = detailQuery.data;
  const previewImagePage = pagesQuery.data?.pages.find((page) => page.has_image) ?? null;
  const previewRawUrl =
    previewDetail && previewImagePage
      ? api.pageImageUrl(previewDetail.id, previewImagePage.page_no, 110)
      : "";
  const previewAsset = useAssetUrl(api, previewRawUrl);

  useEffect(() => {
    setPreviewImageFailed(false);
  }, [selectedId]);

  // Roving tabindex: move DOM focus to the newly selected row after j/k.
  useEffect(() => {
    if (!focusSelectedRef.current) return;
    focusSelectedRef.current = false;
    if (selectedId) rowRefs.current.get(selectedId)?.focus();
  }, [selectedId]);

  const setRowRef = useCallback(
    (id: string) => (node: HTMLDivElement | null) => {
      if (node) rowRefs.current.set(id, node);
      else rowRefs.current.delete(id);
    },
    [],
  );

  const approveInvoice = useCallback(
    async (docId: string | null) => {
      if (!docId || approving) return;
      const queueKey = ["documents", queueParams] as const;
      const currentItems = queryClient.getQueryData<DocumentList>(queueKey)?.items ?? items;
      const doc = currentItems.find((item) => item.id === docId) ?? null;
      setApproving(true);
      try {
        await api.approveDocument(docId);
        const nextId = nextSelectedAfterRemoval(
          currentItems.map((item) => item.id),
          docId,
        );
        queryClient.setQueryData<DocumentList>(queueKey, (previous) =>
          previous
            ? {
                ...previous,
                items: previous.items.filter((item) => item.id !== docId),
                total: Math.max(0, previous.total - 1),
              }
            : previous,
        );
        setSelectedId(nextId);
        queryClient.invalidateQueries({ queryKey: ["documents"] });
        queryClient.invalidateQueries({ queryKey: ["document", docId] });
        queryClient.invalidateQueries({ queryKey: ["stats"] });
        toast({
          tone: "success",
          title: "Invoice approved",
          description: `${doc?.supplier_name?.trim() || doc?.filename || "The invoice"} was approved and leaves the review queue.`,
        });
      } catch (error) {
        if (isApiError(error) && (error.status === 409 || error.code === "OPEN_FINDINGS")) {
          toast({
            tone: "error",
            title: "Findings need confirmation before approval",
            description: "Resolve or ignore the open findings first.",
          });
        } else {
          toast({
            tone: "error",
            title: "Couldn't approve invoice",
            description: errorMessage(error),
          });
        }
      } finally {
        setApproving(false);
      }
    },
    [api, approving, items, queryClient, queueParams, toast],
  );

  const handleRowClick = useCallback((id: string) => {
    setSelectedId(id);
    rowRefs.current.get(id)?.focus();
  }, []);

  const handleQueueKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!shouldHandleQueueShortcut(event, event.target)) return;
    const { key } = event;

    if (key === "j" || key === "ArrowDown" || key === "k" || key === "ArrowUp") {
      if (items.length === 0) return;
      event.preventDefault();
      const delta = key === "j" || key === "ArrowDown" ? 1 : -1;
      const nextIndex = nextRowIndex(selectedIndex, items.length, delta);
      const nextDoc = items[nextIndex] ?? null;
      if (!nextDoc) return;
      if (nextDoc.id === selectedId) {
        rowRefs.current.get(nextDoc.id)?.focus();
        return;
      }
      focusSelectedRef.current = true;
      setSelectedId(nextDoc.id);
      return;
    }

    if (key === "Enter") {
      if (!selectedId) return;
      event.preventDefault();
      navigate(`/documents/${selectedId}`);
      return;
    }

    if (key === "a" || key === "A") {
      if (!selectedId) return;
      event.preventDefault();
      void approveInvoice(selectedId);
      return;
    }

    if (key === "?") {
      event.preventDefault();
      setHelpOpen(true);
    }
  };

  const progressText = queueQuery.isLoading
    ? "Loading review queue…"
    : items.length === 0
      ? "0 documents waiting"
      : selectedIndex >= 0 && selectedDoc
        ? `${selectedIndex + 1} of ${items.length} · ${reviewReason(selectedDoc)}`
        : `${items.length} waiting`;

  const renderPreviewBody = (detail: DocumentDetail) => {
    const fields = detailFields(detail);
    const confidence = detail.extraction?.confidence ?? {};
    const openFindings = sortOpenFindings(detail.findings);
    const summary = summarizeFindings(detail.findings);
    const displayName =
      fields.supplier ?? (detail.filename?.trim() || detail.original_filename?.trim() || "Untitled document");
    const pages = pagesQuery.data?.pages ?? [];
    const imagePage = pages.find((page) => page.has_image) ?? null;
    const totalPages = Math.max(1, pages.length > 0 ? pages.length : (detail.page_count ?? 1));

    return (
      <div className="flex min-h-0 flex-col">
        <div className="border-b border-border p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h2
                id="review-preview-heading"
                className="truncate text-base font-semibold tracking-[-0.01em] text-text"
                title={displayName}
              >
                {displayName}
              </h2>
              <p className="mt-0.5 break-words text-sm text-muted">
                {fields.invoiceNumber ? `${fields.invoiceNumber} · ` : ""}
                {detail.filename}
              </p>
            </div>
            <StatusBadge
              status={detail.status}
              reviewStatus={detail.review_status}
              needsReview={detail.needs_review}
              isNearDuplicate={detail.is_near_duplicate}
            />
          </div>
        </div>

        <div className="space-y-5 p-5">
          <section
            aria-label="Source preview"
            data-testid="review-source-preview-section"
            className="rounded-lg border border-border bg-raised/40 p-3"
          >
            {pagesQuery.isPending ? (
              <div role="status" aria-live="polite">
                <Skeleton className="h-40 w-full rounded-lg" />
                <span className="sr-only">Loading source preview…</span>
              </div>
            ) : pagesQuery.isError ? (
              <p className="text-xs text-muted">Preview unavailable.</p>
            ) : imagePage ? (
              previewImageFailed || previewAsset.error ? (
                <p className="text-xs text-muted">Preview unavailable.</p>
              ) : !previewAsset.url ? (
                <div role="status" aria-live="polite">
                  <Skeleton className="h-40 w-full rounded-lg" />
                  <span className="sr-only">Loading source preview…</span>
                </div>
              ) : (
                <>
                  <img
                    data-testid="review-source-preview"
                    src={previewAsset.url}
                    alt={`Page ${imagePage.page_no} of ${detail.filename}`}
                    className="max-h-56 w-full rounded-lg border border-border bg-white object-contain"
                    loading="lazy"
                    onError={() => setPreviewImageFailed(true)}
                  />
                  <p className="mt-1.5 text-xs text-muted">
                    Page {imagePage.page_no} of {totalPages} · source preview
                  </p>
                </>
              )
            ) : (
              <p className="text-xs leading-5 text-muted">
                No page preview for spreadsheets — check Line items in the document.
              </p>
            )}
          </section>

          <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
            <PreviewField
              label="Supplier"
              value={fields.supplier ?? "—"}
              confidence={confidenceScore(confidence, "supplier_name")}
            />
            <PreviewField
              label="Invoice number"
              value={fields.invoiceNumber ?? "—"}
              confidence={confidenceScore(confidence, "invoice_number")}
            />
            <PreviewField
              label="Invoice date"
              value={fmtDate(fields.invoiceDate)}
              confidence={confidenceScore(confidence, "invoice_date")}
            />
            <PreviewField
              label="Total (incl. tax)"
              value={fmtMoney(fields.total, fields.currency)}
              confidence={confidenceScore(confidence, "total")}
              numeric
            />
          </dl>

          <section aria-labelledby="review-findings-heading">
            <h3 id="review-findings-heading" className="text-sm font-semibold text-text">
              Findings to confirm
              {openFindings.length > 0 ? (
                <span className="ml-1.5 font-normal text-muted">({openFindings.length})</span>
              ) : null}
            </h3>
            {openFindings.length === 0 ? (
              <p className="mt-1.5 text-sm leading-6 text-muted">
                No open findings. Check the fields against the document before approving.
              </p>
            ) : (
              <>
                <p data-testid="review-findings-context" className="mt-1 text-xs leading-5 text-muted">
                  Validation checks on the extracted data — extraction finished, so these are not
                  processing errors. Findings marked "Needs confirmation to approve" hold approval
                  until you resolve or ignore them; a Warning can too.
                </p>
                <ul className="mt-2 space-y-2">
                {openFindings.map((finding) => {
                  const comparison = findingComparison(finding);
                  return (
                    <li
                      key={finding.id}
                      className="rounded-lg border border-border bg-raised/60 p-3"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <SeverityBadge severity={finding.severity} />
                        <span className="text-sm font-medium text-text">
                          {ruleLabel(finding.rule_code)}
                        </span>
                        {finding.blocks_auto_approval ? (
                          <Badge tone="neutral">Needs confirmation to approve</Badge>
                        ) : null}
                      </div>
                      <p className="mt-1.5 text-sm leading-6 text-text">{finding.message}</p>
                      {comparison.expected || comparison.actual ? (
                        <p className="mt-1 text-xs leading-5 text-muted">
                          {comparison.expected ? <span>Expected: {comparison.expected}</span> : null}
                          {comparison.expected && comparison.actual ? " · " : null}
                          {comparison.actual ? <span>Actual: {comparison.actual}</span> : null}
                        </p>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
              </>
            )}
          </section>

          {summary.blocking > 0 ? (
            <p
              id="review-blocked-hint"
              className="flex items-start gap-2 rounded-lg border border-warning/35 bg-warning-soft px-3 py-2 text-[0.8125rem] leading-5 text-warning-strong"
            >
              <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                {summary.blocking === 1
                  ? "1 finding needs confirmation before you can approve — resolve or ignore it above."
                  : `${summary.blocking} findings need confirmation before you can approve — resolve or ignore each one above.`}
              </span>
            </p>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2 border-t border-border p-5 pt-4">
          <Button
            data-testid="review-approve"
            aria-describedby={summary.blocking > 0 ? "review-blocked-hint" : undefined}
            leftIcon={<Check />}
            loading={approving}
            loadingLabel="Approving…"
            onClick={() => void approveInvoice(detail.id)}
          >
            Approve invoice
          </Button>
          <Link
            to={`/documents/${detail.id}`}
            data-testid="review-open-detail"
            className={SECONDARY_LINK_CLASS}
          >
            <ExternalLink aria-hidden="true" className="h-4 w-4" />
            Open document
          </Link>
        </div>
      </div>
    );
  };

  const renderPreview = () => {
    if (!selectedId) {
      return (
        <div className="flex min-h-[20rem] flex-col items-center justify-center gap-2 p-8 text-center">
          <Eye aria-hidden="true" className="h-6 w-6 text-muted" />
          <p className="text-sm font-medium text-text">Select a document to preview it.</p>
          <p className="text-xs text-muted">Use j and k to move through the queue.</p>
        </div>
      );
    }
    if (detailQuery.isLoading) {
      return (
        <div role="status" aria-live="polite" className="p-5">
          <span className="sr-only">Loading document preview…</span>
          <Skeleton className="h-5 w-48" />
          <Skeleton className="mt-2 h-3.5 w-36" />
          <div className="mt-4 flex gap-2">
            <Skeleton className="h-5 w-24 rounded-full" />
            <Skeleton className="h-5 w-20 rounded-full" />
          </div>
          <div className="mt-6 grid gap-3 sm:grid-cols-2">
            {[0, 1, 2, 3].map((index) => (
              <div key={index}>
                <Skeleton className="h-3 w-20" />
                <Skeleton className="mt-1.5 h-4 w-32" />
              </div>
            ))}
          </div>
        </div>
      );
    }
    if (detailQuery.isError) {
      return (
        <ErrorState
          title="Couldn't load this document"
          message={errorMessage(detailQuery.error)}
          onRetry={() => {
            void detailQuery.refetch();
          }}
        />
      );
    }
    if (detailQuery.data) return renderPreviewBody(detailQuery.data);
    return null;
  };

  const shortcutsDialog = (
    <Dialog
      open={helpOpen}
      onClose={() => setHelpOpen(false)}
      title="Keyboard shortcuts"
      description={QUEUE_SHORTCUTS_NOTE}
      size="sm"
      footer={
        <Button variant="secondary" onClick={() => setHelpOpen(false)}>
          Close
        </Button>
      }
    >
      <div data-testid="review-shortcuts-help">
        <dl className="divide-y divide-border">
          {QUEUE_SHORTCUTS.map((item) => (
            <div key={item.label} className="flex items-center justify-between gap-4 py-2">
              <dt className="flex flex-wrap items-center gap-1">
                {item.keys.map((key) => (
                  <kbd
                    key={key}
                    className="inline-flex min-h-6 min-w-6 items-center justify-center rounded-md border border-border bg-raised px-1.5 font-mono text-xs text-text"
                  >
                    {key}
                  </kbd>
                ))}
              </dt>
              <dd className="text-right text-sm text-text">{item.label}</dd>
            </div>
          ))}
        </dl>
      </div>
    </Dialog>
  );

  return (
    <section data-testid="review-queue-page" className="space-y-5">
      <PageHeader
        title="Review queue"
        description="Documents waiting for a person to check them — one row per invoice, oldest first."
        actions={
          <Field label="Type" className="w-48">
            <Select
              data-testid="review-filter-doc-type"
              value={docType}
              onChange={(event) => setDocType(event.target.value)}
            >
              <option value="">All types</option>
              {DOCUMENT_TYPE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </Field>
        }
      />

      {queueQuery.isLoading ? (
        <div
          data-testid="review-list-skeleton"
          role="status"
          aria-live="polite"
          className="grid gap-4 md:grid-cols-[minmax(0,23rem)_minmax(0,1fr)] md:items-start"
        >
          <div className="rounded-xl border border-border bg-surface p-4 shadow-xs">
            <Skeleton className="h-4 w-36" />
            <div className="mt-4 space-y-2">
              {[0, 1, 2, 3].map((index) => (
                <Skeleton key={index} className="h-[4.75rem] w-full rounded-xl" />
              ))}
            </div>
          </div>
          <div className="rounded-xl border border-border bg-surface p-5 shadow-xs">
            <Skeleton className="h-5 w-48" />
            <Skeleton className="mt-2 h-3.5 w-36" />
            <div className="mt-6 grid gap-3 sm:grid-cols-2">
              {[0, 1, 2, 3].map((index) => (
                <div key={index}>
                  <Skeleton className="h-3 w-20" />
                  <Skeleton className="mt-1.5 h-4 w-32" />
                </div>
              ))}
            </div>
            <span className="sr-only">Loading review queue…</span>
          </div>
        </div>
      ) : queueQuery.isError ? (
        <div className="rounded-xl border border-border bg-surface">
          <ErrorState
            title="Couldn't load the review queue"
            message={errorMessage(queueQuery.error)}
            onRetry={() => {
              void queueQuery.refetch();
            }}
          />
        </div>
      ) : items.length === 0 ? (
        <div data-testid="review-empty" className="rounded-xl border border-border bg-surface">
          <EmptyState
            icon={<ClipboardCheck />}
            title="Nothing needs review"
            description="Completed documents that pass validation are auto-approved."
            action={
              <>
                <Link to="/documents" className={SECONDARY_LINK_CLASS}>
                  View all documents
                </Link>
                <Link to="/upload" className={PRIMARY_LINK_CLASS}>
                  Upload documents
                </Link>
              </>
            }
          />
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-[minmax(0,23rem)_minmax(0,1fr)] md:items-start">
          <div className="rounded-xl border border-border bg-surface shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
              <h2 className="text-sm font-semibold text-text">Waiting for review</h2>
              <p
                data-testid="review-progress"
                role="status"
                aria-live="polite"
                className="text-xs text-muted"
              >
                {progressText}
              </p>
            </div>
            <div
              id={LISTBOX_ID}
              role="listbox"
              aria-label="Documents needing review"
              aria-orientation="vertical"
              data-testid="review-list"
              onKeyDown={handleQueueKeyDown}
              className="scrollbar-thin max-h-[60vh] overflow-y-auto"
            >
              {items.map((doc) => {
                const active = doc.id === selectedId;
                const supplier =
                  doc.supplier_name?.trim() ||
                  doc.filename?.trim() ||
                  doc.original_filename?.trim() ||
                  "Untitled document";
                const invoiceNumber = doc.invoice_number?.trim() || null;
                return (
                  <div
                    key={doc.id}
                    ref={setRowRef(doc.id)}
                    id={`review-option-${doc.id}`}
                    role="option"
                    aria-selected={active}
                    data-testid="review-row"
                    data-document-id={doc.id}
                    tabIndex={active ? 0 : -1}
                    onClick={() => handleRowClick(doc.id)}
                    onDoubleClick={() => navigate(`/documents/${doc.id}`)}
                    className={cn(
                      "flex cursor-pointer flex-col gap-1.5 border-b border-border px-4 py-3 transition-colors last:border-b-0 hover:bg-raised/70",
                      active && "bg-accent-soft shadow-[inset_3px_0_0_0_var(--accent)]",
                    )}
                  >
                    <div className="flex items-baseline justify-between gap-3">
                      <span
                        className="min-w-0 truncate text-sm font-medium text-text"
                        title={supplier}
                      >
                        {supplier}
                      </span>
                      <span className="shrink-0 whitespace-nowrap text-sm font-semibold tabular text-text">
                        {fmtMoney(doc.total, doc.currency)}
                      </span>
                    </div>
                    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted">
                      <span className="whitespace-nowrap text-[0.8125rem] font-medium text-text">
                        {invoiceNumber ?? doc.filename}
                      </span>
                      {invoiceNumber ? (
                        <span className="min-w-0 truncate" title={doc.filename}>
                          {doc.filename}
                        </span>
                      ) : null}
                      {doc.invoice_date ? (
                        <span className="whitespace-nowrap">· {fmtDate(doc.invoice_date)}</span>
                      ) : null}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <StatusBadge
                        status={doc.status}
                        reviewStatus={doc.review_status}
                        needsReview={doc.needs_review}
                        isNearDuplicate={doc.is_near_duplicate}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1 border-t border-border px-4 py-2.5 text-xs text-muted">
              <span>j / k move · Enter open · a approve ·</span>
              <button
                type="button"
                data-testid="review-shortcuts"
                onClick={() => setHelpOpen(true)}
                className="inline-flex min-h-6 items-center rounded px-1 text-xs font-semibold text-accent underline underline-offset-2 hover:decoration-2"
              >
                ? shortcuts
              </button>
            </div>
          </div>

          <section
            data-testid="review-preview"
            aria-label="Document preview"
            className="rounded-xl border border-border bg-surface shadow-xs"
          >
            {renderPreview()}
          </section>
        </div>
      )}

      {shortcutsDialog}
    </section>
  );
}
