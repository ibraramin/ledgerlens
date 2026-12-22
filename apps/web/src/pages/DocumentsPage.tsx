import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Download,
  FileText,
  Filter,
  RefreshCw,
  Trash2,
  Upload,
} from "lucide-react";
import {
  Badge,
  Button,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  PageHeader,
  Select,
  SkeletonTable,
  Spinner,
  useToast,
} from "../components/ui";
import { useApi } from "../data/DataContext";
import { IS_DEMO } from "../data/mode";
import { errorMessage } from "../lib/api-error";
import { saveBlob } from "../lib/download";
import { pluralize } from "../lib/format";
import type { DocumentSort, DocumentSummary, ExportFormat } from "../types";
import { DocumentsTable } from "./documents/DocumentsTable";
import { FilterPanel } from "./documents/FilterPanel";
import {
  PAGE_SIZES,
  clearAllFilters,
  clearFilter,
  countActiveFilters,
  describeRange,
  exportFallbackFilename,
  parseDocumentsSearchParams,
  toApiParams,
  toExportBody,
  toSearchParams,
  toggleSort,
  updateFilters,
  updatePaging,
  type DocumentsQueryState,
  type FilterKey,
  type FilterPatch,
} from "./documents/helpers";
import { useMediaQuery } from "./documents/useMediaQuery";

const PRIMARY_LINK_CLASS =
  "inline-flex h-9 items-center justify-center gap-2 rounded-lg bg-accent px-3.5 text-sm font-medium text-accent-fg shadow-xs transition-colors hover:bg-accent-hover no-underline";

/**
 * Documents list (Plan 5): URL-synced filters above a sortable, paginated
 * table (virtualized for long pages), collapsible on narrow screens, with
 * row/bulk reprocess and delete plus exports of the current filters.
 */
export default function DocumentsPage() {
  const api = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const narrow = useMediaQuery("(max-width: 767px)");

  const state = useMemo(() => parseDocumentsSearchParams(searchParams), [searchParams]);
  const signature = useMemo(() => toSearchParams(state).toString(), [state]);

  const mutateState = useCallback(
    (updater: (current: DocumentsQueryState) => DocumentsQueryState) => {
      setSearchParams((previous) => toSearchParams(updater(parseDocumentsSearchParams(previous))), {
        replace: true,
      });
    },
    [setSearchParams],
  );

  const apiParams = useMemo(() => toApiParams(state), [state]);
  const query = useQuery({
    queryKey: ["documents", apiParams],
    queryFn: () => api.listDocuments(apiParams),
    placeholderData: keepPreviousData,
  });

  const data = query.data;
  const rows = data?.items ?? [];
  const total = data?.total ?? 0;
  const activeCount = countActiveFilters(state);
  const filtered = activeCount > 0;
  const range = describeRange(state.offset, rows.length, total);

  // Selection lives per current view (filters/sort/page); clear when those change.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set<string>());
  useEffect(() => {
    setSelectedIds(new Set<string>());
  }, [signature]);

  const [pendingIds, setPendingIds] = useState<Set<string>>(() => new Set<string>());
  const [exporting, setExporting] = useState<ExportFormat | null>(null);
  const [bulkBusy, setBulkBusy] = useState<"reprocess" | "delete" | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<DocumentSummary | null>(null);
  const [bulkDeleteOpen, setBulkDeleteOpen] = useState(false);
  const [announcement, setAnnouncement] = useState("");

  const selectedCount = selectedIds.size;

  const invalidateDocuments = useCallback(
    (options?: { job?: boolean; documentId?: string }) => {
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      if (options?.job) queryClient.invalidateQueries({ queryKey: ["jobs"] });
      if (options?.documentId) {
        queryClient.invalidateQueries({ queryKey: ["document", options.documentId] });
        queryClient.invalidateQueries({ queryKey: ["document-history", options.documentId] });
      }
    },
    [queryClient],
  );

  // Recover if deletions/filtering leave the offset past the last page.
  useEffect(() => {
    if (!data) return;
    if (data.items.length > 0 || data.total === 0 || data.offset === 0) return;
    const lastOffset = Math.max(0, Math.floor((data.total - 1) / state.limit) * state.limit);
    if (lastOffset !== state.offset) {
      mutateState((current) => ({ ...current, offset: lastOffset }));
    }
  }, [data, state.limit, state.offset, mutateState]);

  const setRowPending = useCallback((id: string, pending: boolean) => {
    setPendingIds((previous) => {
      const next = new Set(previous);
      if (pending) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);

  const handleSort = useCallback(
    (column: DocumentSort) => {
      mutateState((current) => toggleSort(current, column));
    },
    [mutateState],
  );

  const handleFilterChange = useCallback(
    (patch: FilterPatch) => {
      mutateState((current) => updateFilters(current, patch));
    },
    [mutateState],
  );

  const handleClearAll = useCallback(() => {
    mutateState((current) => clearAllFilters(current));
  }, [mutateState]);

  const handleClearFilter = useCallback(
    (key: FilterKey) => {
      mutateState((current) => clearFilter(current, key));
    },
    [mutateState],
  );

  const handlePageSize = useCallback(
    (limit: number) => {
      mutateState((current) => updatePaging(current, { limit }));
    },
    [mutateState],
  );

  const handleOffset = useCallback(
    (offset: number) => {
      mutateState((current) => updatePaging(current, { offset }));
    },
    [mutateState],
  );

  const toggleRow = useCallback((id: string, selected: boolean) => {
    setSelectedIds((previous) => {
      const next = new Set(previous);
      if (selected) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);

  const toggleAll = useCallback(
    (selected: boolean) => {
      setSelectedIds((previous) => {
        const next = new Set(previous);
        for (const row of rows) {
          if (selected) next.add(row.id);
          else next.delete(row.id);
        }
        return next;
      });
    },
    [rows],
  );

  // -------------------------------------------------------------------------
  // Mutations
  // -------------------------------------------------------------------------

  const handleReprocess = useCallback(
    async (doc: DocumentSummary) => {
      setRowPending(doc.id, true);
      try {
        await api.reprocessDocument(doc.id);
        toast({
          tone: "success",
          title: "Reprocessing document",
          description: `${doc.filename} is queued to be processed again.`,
        });
        setAnnouncement(`${doc.filename} queued for reprocessing.`);
        invalidateDocuments({ job: true, documentId: doc.id });
      } catch (error) {
        toast({
          tone: "error",
          title: `Couldn't reprocess ${doc.filename}`,
          description: errorMessage(error),
        });
      } finally {
        setRowPending(doc.id, false);
      }
    },
    [api, invalidateDocuments, setRowPending, toast],
  );

  const handleRequestDelete = useCallback((doc: DocumentSummary) => {
    setDeleteTarget(doc);
  }, []);

  const confirmSingleDelete = useCallback(async () => {
    const target = deleteTarget;
    if (!target) return;
    setRowPending(target.id, true);
    try {
      await api.deleteDocument(target.id);
      setSelectedIds((previous) => {
        const next = new Set(previous);
        next.delete(target.id);
        return next;
      });
      queryClient.removeQueries({ queryKey: ["document", target.id] });
      queryClient.removeQueries({ queryKey: ["document-history", target.id] });
      invalidateDocuments();
      setDeleteTarget(null);
      toast({
        tone: "success",
        title: "Document deleted",
        description: `${target.filename} and its findings were removed.`,
      });
      setAnnouncement(`${target.filename} deleted.`);
    } catch (error) {
      setDeleteTarget(null);
      toast({
        tone: "error",
        title: `Couldn't delete ${target.filename}`,
        description: errorMessage(error),
      });
    } finally {
      setRowPending(target.id, false);
    }
  }, [api, deleteTarget, invalidateDocuments, queryClient, setRowPending, toast]);

  const handleBulkReprocess = useCallback(async () => {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    setBulkBusy("reprocess");
    let succeeded = 0;
    const failures: string[] = [];
    for (const id of ids) {
      try {
        await api.reprocessDocument(id);
        succeeded += 1;
      } catch (error) {
        failures.push(errorMessage(error));
      }
    }
    if (failures.length === 0) {
      toast({
        tone: "success",
        title: `Reprocessing ${pluralize(succeeded, "document")}`,
        description: "The documents are queued to be processed again.",
      });
      setAnnouncement(`${pluralize(succeeded, "document")} queued for reprocessing.`);
    } else if (succeeded > 0) {
      toast({
        tone: "error",
        title: `Reprocessed ${succeeded} of ${ids.length} documents`,
        description: `Couldn't reprocess ${pluralize(failures.length, "document")}: ${failures[0]}`,
      });
      setAnnouncement(`${succeeded} of ${ids.length} documents queued for reprocessing.`);
    } else {
      toast({
        tone: "error",
        title: `Couldn't reprocess ${pluralize(ids.length, "document")}`,
        description: failures[0] ?? "Try again.",
      });
    }
    for (const id of ids) {
      queryClient.invalidateQueries({ queryKey: ["document", id] });
      queryClient.invalidateQueries({ queryKey: ["document-history", id] });
    }
    invalidateDocuments({ job: true });
    setBulkBusy(null);
  }, [api, invalidateDocuments, queryClient, selectedIds, toast]);

  const handleBulkDelete = useCallback(async () => {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) {
      setBulkDeleteOpen(false);
      return;
    }
    setBulkBusy("delete");
    const results = await Promise.allSettled(ids.map((id) => api.deleteDocument(id)));
    const succeeded = results.filter((result) => result.status === "fulfilled").length;
    const failed = results.length - succeeded;
    const firstFailure = results.find(
      (result): result is PromiseRejectedResult => result.status === "rejected",
    )?.reason;
    setSelectedIds(new Set<string>());
    for (const id of ids) {
      queryClient.removeQueries({ queryKey: ["document", id] });
      queryClient.removeQueries({ queryKey: ["document-history", id] });
    }
    invalidateDocuments();
    setBulkBusy(null);
    setBulkDeleteOpen(false);
    if (failed === 0) {
      toast({
        tone: "success",
        title: `${pluralize(succeeded, "document")} deleted`,
        description: "The documents, their findings and audit history were removed.",
      });
      setAnnouncement(`${pluralize(succeeded, "document")} deleted.`);
    } else if (succeeded > 0) {
      toast({
        tone: "error",
        title: `${succeeded} of ${ids.length} documents deleted`,
        description: `Couldn't delete ${pluralize(failed, "document")}: ${errorMessage(firstFailure)}`,
      });
      setAnnouncement(`${succeeded} of ${ids.length} documents deleted.`);
    } else {
      toast({
        tone: "error",
        title: `Couldn't delete ${pluralize(ids.length, "document")}`,
        description: errorMessage(firstFailure),
      });
    }
  }, [api, invalidateDocuments, queryClient, selectedIds, toast]);

  const handleExport = useCallback(
    async (format: ExportFormat) => {
      if (format === "xlsx" && IS_DEMO) {
        toast({
          tone: "info",
          title: "XLSX export is available in the live stack",
          description: "Demo mode exports CSV and JSON from this browser.",
        });
        return;
      }
      setExporting(format);
      try {
        const result = await api.exportDocuments(toExportBody(state, format));
        const filename = result.filename || exportFallbackFilename(format);
        saveBlob(result.blob, filename);
        toast({
          tone: "success",
          title: `${format.toUpperCase()} export downloaded`,
          description: filtered ? `${filename} · current filters applied` : filename,
        });
        setAnnouncement(`${format.toUpperCase()} export downloaded.`);
      } catch (error) {
        toast({
          tone: "error",
          title: `Couldn't export ${format.toUpperCase()}`,
          description: errorMessage(error),
        });
      } finally {
        setExporting(null);
      }
    },
    [api, filtered, state, toast],
  );

  // -------------------------------------------------------------------------
  // Render
  // -------------------------------------------------------------------------

  const filterPanel = (
    <FilterPanel
      state={state}
      onChange={handleFilterChange}
      onClearAll={handleClearAll}
      onClearFilter={handleClearFilter}
    />
  );

  const exportButtons = (
    <>
      <Button
        variant="secondary"
        size="sm"
        data-testid="documents-export-csv"
        leftIcon={<Download />}
        loading={exporting === "csv"}
        loadingLabel="Exporting…"
        onClick={() => void handleExport("csv")}
      >
        Export CSV
      </Button>
      <Button
        variant="secondary"
        size="sm"
        data-testid="documents-export-json"
        leftIcon={<Download />}
        loading={exporting === "json"}
        loadingLabel="Exporting…"
        onClick={() => void handleExport("json")}
      >
        Export JSON
      </Button>
      <Button
        variant="secondary"
        size="sm"
        data-testid="documents-export-xlsx"
        leftIcon={<Download />}
        loading={exporting === "xlsx"}
        loadingLabel="Exporting…"
        onClick={() => void handleExport("xlsx")}
      >
        Export XLSX
      </Button>
      <Link to="/upload" className={PRIMARY_LINK_CLASS}>
        <Upload aria-hidden="true" className="h-4 w-4" />
        Upload documents
      </Link>
    </>
  );

  return (
    <section data-testid="documents-page" className="space-y-5">
      <PageHeader
        title="Documents"
        description="Search, filter and act on every ingested document."
        actions={exportButtons}
      />

      {filterPanel}

      {selectedCount > 0 ? (
        <div
          data-testid="documents-bulk-bar"
          role="region"
          aria-label="Bulk actions"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-accent/30 bg-accent-soft px-4 py-2.5 shadow-xs"
        >
          <p className="text-sm font-medium text-text">
            {pluralize(selectedCount, "document")} selected
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              data-testid="documents-bulk-reprocess"
              leftIcon={<RefreshCw />}
              loading={bulkBusy === "reprocess"}
              loadingLabel="Reprocessing…"
              onClick={() => void handleBulkReprocess()}
            >
              Reprocess {pluralize(selectedCount, "document")}
            </Button>
            <Button
              variant="danger"
              size="sm"
              data-testid="documents-bulk-delete"
              leftIcon={<Trash2 />}
              loading={bulkBusy === "delete"}
              loadingLabel="Deleting…"
              onClick={() => setBulkDeleteOpen(true)}
            >
              Delete {pluralize(selectedCount, "document")}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              data-testid="documents-bulk-clear"
              onClick={() => setSelectedIds(new Set<string>())}
            >
              Clear selection
            </Button>
          </div>
        </div>
      ) : null}

      {query.isLoading ? (
        <SkeletonTable rows={6} cols={6} checkbox label="Loading documents" />
      ) : query.isError ? (
        <div className="rounded-xl border border-border bg-surface">
          <ErrorState
            title="Couldn't load documents"
            message={errorMessage(query.error)}
            onRetry={() => {
              void query.refetch();
            }}
          />
        </div>
      ) : rows.length === 0 ? (
        filtered ? (
          <div
            data-testid="documents-filtered-empty"
            className="rounded-xl border border-border bg-surface"
          >
            <EmptyState
              icon={<Filter />}
              title="No documents match these filters"
              description="Try removing a filter or widening the date range."
              action={
                <Button
                  variant="secondary"
                  data-testid="documents-clear-filters"
                  onClick={handleClearAll}
                >
                  Clear filters
                </Button>
              }
            />
          </div>
        ) : (
          <div data-testid="documents-empty" className="rounded-xl border border-border bg-surface">
            <EmptyState
              icon={<FileText />}
              title="No documents yet"
              description="Upload invoices, receipts or spreadsheets to start reviewing them."
              action={
                <Link to="/upload" className={PRIMARY_LINK_CLASS}>
                  <Upload aria-hidden="true" className="h-4 w-4" />
                  Upload documents
                </Link>
              }
            />
          </div>
        )
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              {filtered ? <Badge tone="accent">Filtered</Badge> : null}
              <p
                data-testid="documents-summary"
                aria-live="polite"
                className="text-sm text-muted"
              >
                {filtered
                  ? `Showing ${range.from}–${range.to} of ${total} documents matching filters`
                  : `Showing ${range.from}–${range.to} of ${total} documents`}
              </p>
              {query.isFetching ? <Spinner size="sm" /> : null}
            </div>
            {filtered ? (
              <Button
                variant="ghost"
                size="sm"
                data-testid="documents-banner-clear"
                onClick={handleClearAll}
              >
                Clear filters
              </Button>
            ) : null}
          </div>

          <DocumentsTable
            rows={rows}
            sort={state.sort}
            order={state.order}
            onSort={handleSort}
            selectedIds={selectedIds}
            onToggleRow={toggleRow}
            onToggleAll={toggleAll}
            pendingIds={pendingIds}
            onReprocess={(doc) => void handleReprocess(doc)}
            onDelete={handleRequestDelete}
            narrow={narrow}
          />

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface px-4 py-3 shadow-xs">
            <p className="text-sm text-muted">
              {filtered
                ? `Showing ${range.from}–${range.to} of ${total} documents matching filters`
                : `Showing ${range.from}–${range.to} of ${total} documents`}
            </p>
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex items-center gap-1.5">
                <label htmlFor="documents-page-size" className="text-xs text-muted">
                  Rows per page
                </label>
                <Select
                  id="documents-page-size"
                  data-testid="documents-page-size"
                  className="h-8 w-[4.75rem] pl-2.5 pr-8 text-xs"
                  value={String(state.limit)}
                  onChange={(event) => handlePageSize(Number(event.target.value))}
                >
                  {PAGE_SIZES.map((size) => (
                    <option key={size} value={size}>
                      {size}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="documents-prev"
                  disabled={state.offset <= 0}
                  onClick={() => handleOffset(Math.max(0, state.offset - state.limit))}
                >
                  Previous
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="documents-next"
                  disabled={state.offset + state.limit >= total}
                  onClick={() => handleOffset(state.offset + state.limit)}
                >
                  Next
                </Button>
              </div>
            </div>
          </div>
        </>
      )}

      <div role="status" aria-live="polite" className="sr-only">
        {announcement}
      </div>

      <ConfirmDialog
        open={deleteTarget !== null}
        onClose={() => {
          if (!deleteTarget || !pendingIds.has(deleteTarget.id)) setDeleteTarget(null);
        }}
        onConfirm={confirmSingleDelete}
        title="Delete invoice?"
        description="This removes the document, its extraction versions, findings and audit history."
        confirmLabel="Delete document"
        cancelLabel="Keep document"
        tone="danger"
      >
        {deleteTarget ? (
          <p className="break-all font-medium text-text">{deleteTarget.filename}</p>
        ) : null}
      </ConfirmDialog>

      <ConfirmDialog
        open={bulkDeleteOpen}
        onClose={() => {
          if (bulkBusy !== "delete") setBulkDeleteOpen(false);
        }}
        onConfirm={handleBulkDelete}
        title={`Delete ${pluralize(selectedCount, "document")}?`}
        description="This removes the documents, their extraction versions, findings and audit history."
        confirmLabel={`Delete ${pluralize(selectedCount, "document")}`}
        cancelLabel="Keep documents"
        tone="danger"
      />
    </section>
  );
}
