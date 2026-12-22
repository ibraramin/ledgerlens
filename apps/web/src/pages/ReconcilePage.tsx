import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CircleDot,
  FileSpreadsheet,
  Info,
  XCircle,
} from "lucide-react";
import { useApi } from "../data/DataContext";
import { useToast } from "../components/ui/Toast";
import { errorMessage } from "../lib/api-error";
import { fieldLabel } from "../lib/domain";
import { fmtDateTime, fmtNumber, fmtPercent } from "../lib/format";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  EmptyState,
  ErrorState,
  Field,
  Input,
  PageHeader,
  Select,
  Skeleton,
  cn,
} from "../components/ui";
import type {
  DocumentListParams,
  DocumentSummary,
  ReconciliationIn,
  ReconciliationListParams,
  ReconciliationOut,
} from "../types";
import {
  RECONCILE_STATUS_FILTERS,
  autoReconcileToastTitle,
  describeUnmatchedLine,
  differenceLines,
  docDisplayName,
  docOptionLabel,
  formatReconciliationStatus,
  humanizeMethod,
  isUuid,
  normalizeReconcileStatusFilter,
  orderFieldResults,
  orderLinePairs,
  parseRecordIndex,
  shortId,
  summarizeFieldResults,
  summarizeLineItems,
} from "./reconcile/helpers";

const COMPLETED_DOCS_PARAMS: DocumentListParams = {
  status: "completed",
  limit: 100,
  sort: "created_at",
  order: "desc",
};

interface PairErrors {
  source?: string;
  target?: string;
  sourceRecord?: string;
  targetRecord?: string;
  batch?: string;
  form?: string;
}

export default function ReconcilePage() {
  const api = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();

  const statusFilter = normalizeReconcileStatusFilter(searchParams.get("status"));
  const urlSource = searchParams.get("source") ?? "";

  const docsQuery = useQuery({
    queryKey: ["documents", COMPLETED_DOCS_PARAMS],
    queryFn: () => api.listDocuments(COMPLETED_DOCS_PARAMS),
  });

  const listParams = useMemo<ReconciliationListParams>(
    () => ({ limit: 50, ...(statusFilter ? { status: statusFilter } : {}) }),
    [statusFilter],
  );

  const listQuery = useQuery({
    queryKey: ["reconciliations", listParams],
    queryFn: () => api.listReconciliations(listParams),
  });

  const documents = useMemo<DocumentSummary[]>(
    () => docsQuery.data?.items ?? [],
    [docsQuery.data],
  );
  const docMap = useMemo(
    () => new Map(documents.map((doc) => [doc.id, doc] as const)),
    [documents],
  );

  const [selectedReport, setSelectedReport] = useState<ReconciliationOut | null>(null);
  const [sourceId, setSourceId] = useState(urlSource);
  const [targetId, setTargetId] = useState("");
  const [sourceRecord, setSourceRecord] = useState("0");
  const [targetRecord, setTargetRecord] = useState("0");
  const [batchId, setBatchId] = useState("");
  const [formErrors, setFormErrors] = useState<PairErrors>({});
  const [formMessage, setFormMessage] = useState<string | null>(null);

  // Deep link: /reconcile?source=<document id> preselects the source document.
  useEffect(() => {
    if (urlSource) setSourceId(urlSource);
  }, [urlSource]);

  // Keep the selected report fresh from the list; default to the first report.
  useEffect(() => {
    const items = listQuery.data?.items;
    if (!items) return;
    setSelectedReport((previous) => {
      if (previous) {
        const fresh = items.find((item) => item.id === previous.id);
        return fresh ?? previous;
      }
      return items[0] ?? null;
    });
  }, [listQuery.data]);

  const docName = (id: string) => docDisplayName(docMap.get(id), id);

  function invalidateRelated() {
    void queryClient.invalidateQueries({ queryKey: ["reconciliations"] });
    void queryClient.invalidateQueries({ queryKey: ["documents"] });
    void queryClient.invalidateQueries({ queryKey: ["document"] });
    void queryClient.invalidateQueries({ queryKey: ["stats"] });
  }

  const createMutation = useMutation({
    mutationFn: (body: ReconciliationIn) => api.createReconciliation(body),
    onSuccess: (result) => {
      setFormErrors({});
      setFormMessage(null);
      setSelectedReport(result);
      toast({ title: "Comparison ready", tone: "success" });
      invalidateRelated();
    },
    onError: (error) => {
      const message = errorMessage(error);
      setFormMessage(message);
      toast({ title: "Couldn't compare documents", description: message, tone: "error" });
    },
  });

  const autoMutation = useMutation({
    mutationFn: () => api.autoReconcile(),
    onSuccess: (result) => {
      const title = autoReconcileToastTitle(result.created);
      toast({ title, tone: result.created > 0 ? "success" : "info" });
      if (result.reconciliations.length > 0) {
        setSelectedReport(result.reconciliations[0]);
      }
      invalidateRelated();
    },
    onError: (error) => {
      toast({
        title: "Couldn't auto-match documents",
        description: errorMessage(error),
        tone: "error",
      });
    },
  });

  function validatePair(): PairErrors {
    const errors: PairErrors = {};
    if (!sourceId) errors.source = "Choose a source document.";
    if (!targetId) errors.target = "Choose a target document.";
    const sourceIndex = parseRecordIndex(sourceRecord);
    if (sourceIndex === null) errors.sourceRecord = "Enter a source record index of 0 or more.";
    const targetIndex = parseRecordIndex(targetRecord);
    if (targetIndex === null) errors.targetRecord = "Enter a target record index of 0 or more.";
    if (
      sourceId &&
      targetId &&
      sourceIndex !== null &&
      targetIndex !== null &&
      sourceId === targetId &&
      sourceIndex === targetIndex
    ) {
      errors.form = "Choose two different records to compare.";
    }
    if (batchId.trim() && !isUuid(batchId.trim())) {
      errors.batch =
        "Enter a batch ID in UUID format, like 123e4567-e89b-12d3-a456-426614174000.";
    }
    return errors;
  }

  function handleCompare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const errors = validatePair();
    setFormErrors(errors);
    setFormMessage(null);
    if (Object.keys(errors).length > 0) return;
    createMutation.mutate({
      source_document_id: sourceId,
      target_document_id: targetId,
      source_record_index: Number(sourceRecord),
      target_record_index: Number(targetRecord),
      batch_id: batchId.trim() || undefined,
    });
  }

  function handleStatusFilter(value: string) {
    const next = new URLSearchParams(searchParams);
    if (value) next.set("status", value);
    else next.delete("status");
    setSearchParams(next, { replace: true });
  }

  const pairErrorMessages = Array.from(
    new Set([formMessage, ...Object.values(formErrors)].filter((value): value is string => Boolean(value))),
  );
  const hasPairErrors = pairErrorMessages.length > 0;
  const reports = listQuery.data?.items ?? [];
  const sourceMissingFromList =
    Boolean(sourceId) && docsQuery.isSuccess && !docMap.has(sourceId);

  return (
    <div data-testid="reconcile-page" className="space-y-6">
      <PageHeader
        title="Reconcile"
        description="Compare extracted fields between two documents — e.g. an invoice and its spreadsheet — and see exactly what differs."
        actions={
          <Button
            data-testid="reconcile-auto"
            loading={autoMutation.isPending}
            loadingLabel="Matching…"
            leftIcon={<FileSpreadsheet />}
            onClick={() => autoMutation.mutate()}
          >
            Auto-match spreadsheets to invoices
          </Button>
        }
      />

      <Card>
        <CardHeader
          title="Compare a pair"
          description="Pick a source and a target record. Both documents must be completed."
        />
        <CardContent>
          <form onSubmit={handleCompare} noValidate className="space-y-4">
            {docsQuery.isError ? (
              <ErrorState
                title="Couldn't load completed documents"
                message={errorMessage(docsQuery.error)}
                onRetry={() => {
                  void docsQuery.refetch();
                }}
              />
            ) : null}

            {docsQuery.isSuccess && documents.length < 2 ? (
              <p className="rounded-lg border border-info/30 bg-info-soft px-3 py-2 text-[0.8125rem] leading-5 text-info-strong">
                Two completed documents are needed to compare a pair.
              </p>
            ) : null}

            <div className="grid gap-4 md:grid-cols-2">
              <Field id="reconcile-source-field" label="Source document" error={formErrors.source}>
                <Select
                  data-testid="reconcile-source"
                  value={sourceId}
                  disabled={docsQuery.isPending}
                  onChange={(event) => setSourceId(event.target.value)}
                >
                  <option value="">
                    {docsQuery.isPending ? "Loading documents…" : "Choose a source document"}
                  </option>
                  {sourceMissingFromList ? (
                    <option value={sourceId}>{shortId(sourceId)} (not in completed list)</option>
                  ) : null}
                  {documents.map((doc) => (
                    <option key={doc.id} value={doc.id}>
                      {docOptionLabel(doc)}
                    </option>
                  ))}
                </Select>
              </Field>

              <Field id="reconcile-target-field" label="Target document" error={formErrors.target}>
                <Select
                  data-testid="reconcile-target"
                  value={targetId}
                  disabled={docsQuery.isPending}
                  onChange={(event) => setTargetId(event.target.value)}
                >
                  <option value="">Choose a target document</option>
                  {documents.map((doc) => (
                    <option key={doc.id} value={doc.id}>
                      {docOptionLabel(doc)}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              <Field
                id="reconcile-source-record-field"
                label="Source record index"
                error={formErrors.sourceRecord}
              >
                <Input
                  data-testid="reconcile-source-record"
                  type="number"
                  min={0}
                  step={1}
                  inputMode="numeric"
                  value={sourceRecord}
                  onChange={(event) => setSourceRecord(event.target.value)}
                />
              </Field>

              <Field
                id="reconcile-target-record-field"
                label="Target record index"
                error={formErrors.targetRecord}
              >
                <Input
                  data-testid="reconcile-target-record"
                  type="number"
                  min={0}
                  step={1}
                  inputMode="numeric"
                  value={targetRecord}
                  onChange={(event) => setTargetRecord(event.target.value)}
                />
              </Field>

              <Field
                id="reconcile-batch-field"
                label="Batch ID"
                hint="UUID, optional"
                error={formErrors.batch}
              >
                <Input
                  data-testid="reconcile-batch"
                  value={batchId}
                  onChange={(event) => setBatchId(event.target.value)}
                />
              </Field>
            </div>

            {hasPairErrors ? (
              <div
                data-testid="reconcile-pair-error"
                role="alert"
                className="flex items-start gap-2 rounded-lg border border-danger/35 bg-danger-soft px-3 py-2 text-[0.8125rem] leading-5 text-danger-strong"
              >
                <AlertCircle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                {pairErrorMessages.length === 1 ? (
                  <p>{pairErrorMessages[0]}</p>
                ) : (
                  <ul className="list-disc space-y-0.5 pl-4">
                    {pairErrorMessages.map((message) => (
                      <li key={message}>{message}</li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="submit"
                data-testid="reconcile-run"
                loading={createMutation.isPending}
                loadingLabel="Comparing…"
              >
                Compare documents
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {listQuery.isError && !selectedReport ? (
        <Card data-testid="reconcile-error">
          <ErrorState
            title="Couldn't load comparisons"
            message={errorMessage(listQuery.error)}
            onRetry={() => {
              void listQuery.refetch();
            }}
          />
        </Card>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
          <Card className="h-fit">
            <CardHeader
              title="Comparison reports"
              description="Select a report to see what differs."
            />
            <CardContent className="space-y-3">
              <Field id="reconcile-filter-status-field" label="Result filter">
                <Select
                  data-testid="reconcile-filter-status"
                  value={statusFilter}
                  onChange={(event) => handleStatusFilter(event.target.value)}
                >
                  {RECONCILE_STATUS_FILTERS.map((option) => (
                    <option key={option.value || "all"} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </Select>
              </Field>

              {listQuery.isError && !listQuery.data ? (
                <ErrorState
                  title="Couldn't load reports"
                  message={errorMessage(listQuery.error)}
                  onRetry={() => {
                    void listQuery.refetch();
                  }}
                />
              ) : listQuery.isPending ? (
                <div role="status" aria-live="polite" className="space-y-2">
                  <span className="sr-only">Loading comparison reports…</span>
                  {[0, 1, 2].map((index) => (
                    <div key={index} className="space-y-2 rounded-lg border border-border p-3">
                      <Skeleton className="h-4 w-3/4" />
                      <Skeleton className="h-3 w-1/2" />
                      <Skeleton className="h-3 w-2/3" />
                    </div>
                  ))}
                </div>
              ) : reports.length === 0 ? (
                <div data-testid="reconcile-empty">
                  <EmptyState
                    icon={<FileSpreadsheet />}
                    title="No comparisons yet"
                    description="Auto-match or compare a pair above to create a reconciliation report."
                    action={
                      statusFilter ? (
                        <Button variant="secondary" size="sm" onClick={() => handleStatusFilter("")}>
                          Show all results
                        </Button>
                      ) : undefined
                    }
                  />
                </div>
              ) : (
                <ul data-testid="reconcile-list" className="space-y-1.5">
                  {reports.map((report) => {
                    const selected = selectedReport?.id === report.id;
                    const sourceDoc = docMap.get(report.source_document_id);
                    const targetDoc = docMap.get(report.target_document_id);
                    return (
                      <li key={report.id}>
                        <button
                          type="button"
                          data-testid="reconcile-list-item"
                          data-reconciliation-id={report.id}
                          aria-current={selected ? "true" : undefined}
                          onClick={() => setSelectedReport(report)}
                          className={cn(
                            "focus-ring w-full rounded-lg border px-3 py-2.5 text-left transition-colors",
                            selected
                              ? "border-accent bg-accent-soft/70 shadow-xs"
                              : "border-border bg-surface hover:bg-raised",
                          )}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <span className="min-w-0 truncate text-sm font-medium text-text">
                              {docDisplayName(sourceDoc, report.source_document_id)}
                            </span>
                            <ReconciliationStatusBadge status={report.status} />
                          </div>
                          <p className="mt-1 truncate text-[0.8125rem] leading-5 text-muted">
                            vs {docDisplayName(targetDoc, report.target_document_id)}
                          </p>
                          <p className="tabular mt-1 text-xs leading-5 text-muted">
                            {fmtDateTime(report.created_at)} · Match score{" "}
                            {fmtNumber(report.score, 2)}
                          </p>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </CardContent>
          </Card>

          {listQuery.isPending && !selectedReport ? (
            <Card>
              <CardContent className="space-y-4">
                <div role="status" aria-live="polite" className="space-y-4">
                  <span className="sr-only">Loading comparison report…</span>
                  <Skeleton className="h-6 w-1/3" />
                  <Skeleton className="h-4 w-1/2" />
                  <Skeleton className="h-40 w-full" />
                  <Skeleton className="h-24 w-full" />
                </div>
              </CardContent>
            </Card>
          ) : selectedReport ? (
            <DiffView
              report={selectedReport}
              sourceDoc={docMap.get(selectedReport.source_document_id)}
              targetDoc={docMap.get(selectedReport.target_document_id)}
              sourceName={docName(selectedReport.source_document_id)}
              targetName={docName(selectedReport.target_document_id)}
            />
          ) : (
            <Card>
              <EmptyState
                icon={<FileSpreadsheet />}
                title="No report selected"
                description="Compare a pair or auto-match documents above, then pick a report from the list."
              />
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

function ReconciliationStatusBadge({
  status,
  testId,
}: {
  status: string;
  testId?: string;
}) {
  const display = formatReconciliationStatus(status);
  const badge = (
    <Badge tone={display.tone} icon={statusIcon(status)}>
      {display.label}
    </Badge>
  );
  if (!testId) return badge;
  return (
    <span data-testid={testId} className="inline-flex">
      {badge}
    </span>
  );
}

function statusIcon(status: string): ReactNode {
  const key = status.trim().toLowerCase();
  if (key === "matched") return <Check />;
  if (key === "partial") return <CircleDot />;
  if (key === "error") return <AlertTriangle />;
  if (key === "mismatched") return <XCircle />;
  return <CircleDot />;
}

interface DiffViewProps {
  report: ReconciliationOut;
  sourceDoc: DocumentSummary | undefined;
  targetDoc: DocumentSummary | undefined;
  sourceName: string;
  targetName: string;
}

function DiffView({ report, sourceDoc, targetDoc, sourceName, targetName }: DiffViewProps) {
  const sourceHref = `/documents/${report.source_document_id}?tab=findings`;
  const targetHref = `/documents/${report.target_document_id}`;
  const orderedFields = orderFieldResults(report.field_results ?? []);
  const fieldSummary = summarizeFieldResults(report.field_results ?? []);
  const lineSummary = summarizeLineItems(report.line_item_results);
  const orderedPairs = orderLinePairs(lineSummary.pairs);
  const createdBy =
    report.created_by === "auto"
      ? "Auto-matched"
      : report.created_by
        ? "Compared by user"
        : "Created";

  return (
    <Card data-testid="reconcile-diff">
      <CardHeader
        title="Comparison report"
        description={`Match score ${fmtNumber(report.score, 2)} · ${createdBy} · ${fmtDateTime(
          report.created_at,
        )}`}
        actions={<ReconciliationStatusBadge status={report.status} testId="reconcile-status" />}
      />
      <CardContent className="space-y-5">
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="rounded-lg border border-border bg-raised/60 p-3">
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted">Source</p>
            <Link
              to={sourceHref}
              data-testid="reconcile-doc-source-link"
              className="mt-1 inline-block break-words text-sm font-medium"
              title={sourceDoc ? "Open source document findings" : "Open source document"}
            >
              {sourceName}
            </Link>
            {report.source_record_index > 0 ? (
              <p className="mt-0.5 text-xs text-muted">Record {report.source_record_index}</p>
            ) : null}
            <p className="mt-1 text-xs text-muted">Opens the source invoice findings</p>
          </div>
          <div className="rounded-lg border border-border bg-raised/60 p-3">
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-muted">Target</p>
            <Link
              to={targetHref}
              data-testid="reconcile-doc-target-link"
              className="mt-1 inline-block break-words text-sm font-medium"
              title={targetDoc ? "Open target document" : "Open target document"}
            >
              {targetName}
            </Link>
            {report.target_record_index > 0 ? (
              <p className="mt-0.5 text-xs text-muted">Record {report.target_record_index}</p>
            ) : null}
          </div>
        </div>

        {report.status !== "matched" ? (
          <div className="flex items-start gap-2 rounded-lg border border-warning/35 bg-warning-soft px-3 py-2 text-[0.8125rem] leading-5 text-warning-strong">
            <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
            <p>
              Differences also add a cross-document finding to the source invoice.{" "}
              <Link to={sourceHref} className="font-medium">
                View source invoice findings
              </Link>
            </p>
          </div>
        ) : null}

        <section aria-labelledby="reconcile-fields-heading" className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="reconcile-fields-heading" className="text-sm font-semibold text-text">
              Fields
            </h3>
            <p className="tabular text-[0.8125rem] text-muted">
              {fieldSummary.matched} of {fieldSummary.total} fields match
            </p>
          </div>
          <div className="scrollbar-thin overflow-x-auto rounded-lg border border-border">
            <table data-testid="reconcile-field-table" className="w-full text-sm">
              <caption className="sr-only">
                Field differences between the source and target documents
              </caption>
              <thead className="bg-raised/70 text-xs uppercase tracking-wide text-muted">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left">
                    Field
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    Source value
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    Target value
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    Result
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    How compared
                  </th>
                </tr>
              </thead>
              <tbody>
                {orderedFields.map((result) => {
                  const mismatch = result.status !== "match";
                  return (
                    <tr
                      key={result.field}
                      data-testid="reconcile-field-row"
                      data-field={result.field}
                      className={cn(
                        "border-t border-border align-top",
                        mismatch && "bg-danger-soft/60",
                      )}
                    >
                      <th scope="row" className="px-3 py-2 text-left font-medium text-text">
                        {fieldLabel(result.field)}
                      </th>
                      <td className="px-3 py-2 text-text">
                        {mismatch ? (
                          <>
                            <span aria-hidden="true" className="font-semibold">
                              −{" "}
                            </span>
                            <span className="sr-only">Source: </span>
                          </>
                        ) : null}
                        <span className="tabular">{displayCell(result.source_value)}</span>
                      </td>
                      <td className="px-3 py-2 text-text">
                        {mismatch ? (
                          <>
                            <span aria-hidden="true" className="font-semibold">
                              +{" "}
                            </span>
                            <span className="sr-only">Target: </span>
                          </>
                        ) : null}
                        <span className="tabular">{displayCell(result.target_value)}</span>
                      </td>
                      <td className="px-3 py-2">
                        {mismatch ? (
                          <Badge tone="danger" icon={<XCircle />}>
                            Mismatch
                          </Badge>
                        ) : (
                          <Badge tone="success" icon={<Check />}>
                            Match
                          </Badge>
                        )}
                      </td>
                      <td className="px-3 py-2 text-[0.8125rem] text-muted">
                        {humanizeMethod(result.method, result.status)}
                      </td>
                    </tr>
                  );
                })}
                {orderedFields.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-3 py-4 text-center text-sm text-muted">
                      No comparable fields were found on these records.
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </section>

        <section
          data-testid="reconcile-line-items"
          aria-labelledby="reconcile-lines-heading"
          className="space-y-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 id="reconcile-lines-heading" className="text-sm font-semibold text-text">
              Line items
            </h3>
            <p className="tabular text-[0.8125rem] text-muted">
              {lineSummary.sourceCount} source · {lineSummary.targetCount} target ·{" "}
              {lineSummary.matchedCount} matched · {lineSummary.mismatchedCount} mismatched
            </p>
          </div>

          {!lineSummary.hasAny ? (
            <p className="rounded-lg border border-border bg-raised/60 px-3 py-2 text-[0.8125rem] text-muted">
              No line items on either document.
            </p>
          ) : (
            <>
              <div className="scrollbar-thin overflow-x-auto rounded-lg border border-border">
                <table className="w-full text-sm">
                  <caption className="sr-only">Line item matches and differences</caption>
                  <thead className="bg-raised/70 text-xs uppercase tracking-wide text-muted">
                    <tr>
                      <th scope="col" className="px-3 py-2 text-left">
                        Source line
                      </th>
                      <th scope="col" className="px-3 py-2 text-left">
                        Target line
                      </th>
                      <th scope="col" className="px-3 py-2 text-left">
                        Result
                      </th>
                      <th scope="col" className="px-3 py-2 text-left">
                        Description match
                      </th>
                      <th scope="col" className="px-3 py-2 text-left">
                        Differences
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {orderedPairs.map((pair, index) => {
                      const mismatch = pair.status !== "match";
                      const lines = differenceLines(pair);
                      return (
                        <tr
                          key={`${pair.source_line_no}-${pair.target_line_no}-${index}`}
                          className={cn(
                            "border-t border-border align-top",
                            mismatch && "bg-danger-soft/50",
                          )}
                        >
                          <td className="tabular px-3 py-2">Line {pair.source_line_no}</td>
                          <td className="tabular px-3 py-2">Line {pair.target_line_no}</td>
                          <td className="px-3 py-2">
                            {mismatch ? (
                              <Badge tone="danger" icon={<XCircle />}>
                                Mismatch
                              </Badge>
                            ) : (
                              <Badge tone="success" icon={<Check />}>
                                Match
                              </Badge>
                            )}
                          </td>
                          <td className="tabular px-3 py-2 text-muted">
                            {fmtPercent(pair.description_similarity)}
                          </td>
                          <td className="px-3 py-2">
                            {lines.length > 0 ? (
                              <ul className="space-y-1 text-[0.8125rem] leading-5 text-text">
                                {lines.map((line, lineIndex) => (
                                  <li key={lineIndex}>{line}</li>
                                ))}
                              </ul>
                            ) : (
                              <span className="text-[0.8125rem] text-muted">No differences</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                    {orderedPairs.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="px-3 py-3 text-center text-[0.8125rem] text-muted">
                          No matched line-item pairs.
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <UnmatchedLines
                  title={`Unmatched source lines (${lineSummary.unmatchedSourceCount})`}
                  items={lineSummary.unmatchedSource}
                />
                <UnmatchedLines
                  title={`Unmatched target lines (${lineSummary.unmatchedTargetCount})`}
                  items={lineSummary.unmatchedTarget}
                />
              </div>
            </>
          )}
        </section>
      </CardContent>
    </Card>
  );
}

function displayCell(value: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const text = String(value).trim();
  return text.length > 0 ? text : "—";
}

function UnmatchedLines({
  title,
  items,
}: {
  title: string;
  items: Array<Record<string, unknown>>;
}) {
  return (
    <div className="rounded-lg border border-border bg-raised/40 p-3">
      <h4 className="text-xs font-semibold uppercase tracking-[0.12em] text-muted">{title}</h4>
      {items.length === 0 ? (
        <p className="mt-2 text-[0.8125rem] text-muted">None</p>
      ) : (
        <ul className="mt-2 space-y-1.5 text-[0.8125rem] leading-5 text-text">
          {items.map((item, index) => {
            const line = describeUnmatchedLine(item);
            return (
              <li key={index}>
                <span className="font-medium">
                  {line.lineNo}: {line.description}
                </span>
                {line.details.length > 0 ? (
                  <span className="block text-muted">{line.details.join(" · ")}</span>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
