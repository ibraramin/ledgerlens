import { useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  CircleSlash,
  Clock,
  Eye,
  LoaderCircle,
  RefreshCw,
  Upload,
  XCircle,
} from "lucide-react";
import { useApi } from "../data/DataContext";
import { useToast } from "../components/ui/Toast";
import { errorMessage } from "../lib/api-error";
import { jobStatusLabel, jobTypeLabel } from "../lib/domain";
import { fmtDateTime, fmtNumber } from "../lib/format";
import {
  Badge,
  Button,
  Card,
  CardContent,
  Dialog,
  EmptyState,
  ErrorState,
  Field,
  PageHeader,
  Select,
  SkeletonTable,
} from "../components/ui";
import type { DocumentListParams, DocumentSummary, JobList, JobListParams, JobOut } from "../types";
import {
  EMPTY_JOB_FILTERS,
  JOB_PAGE_SIZE,
  JOB_QUEUE_OPTIONS,
  JOB_STATUS_OPTIONS,
  JOB_TYPE_OPTIONS,
  applyReprocessResult,
  hasJobFilters,
  jobDocumentLabel,
  jobDurationLabel,
  jobFilterParams,
  jobStatusTone,
  jobsSummaryLine,
  reprocessFailedTitle,
  shortJobId,
  type JobFilters,
} from "./jobs/helpers";

const DOCS_PARAMS: DocumentListParams = { limit: 100, sort: "created_at", order: "desc" };

export default function JobsPage() {
  const api = useApi();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const [filters, setFilters] = useState<JobFilters>({ ...EMPTY_JOB_FILTERS });
  const [offset, setOffset] = useState(0);
  const [detailJob, setDetailJob] = useState<JobOut | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

  const params = useMemo<JobListParams>(
    () => jobFilterParams(filters, offset, JOB_PAGE_SIZE),
    [filters, offset],
  );

  const jobsQuery = useQuery({
    queryKey: ["jobs", params],
    queryFn: () => api.listJobs(params),
  });

  const docsQuery = useQuery({
    queryKey: ["documents", DOCS_PARAMS],
    queryFn: () => api.listDocuments(DOCS_PARAMS),
  });

  const docMap = useMemo(() => {
    const map = new Map<string, DocumentSummary>();
    for (const doc of docsQuery.data?.items ?? []) map.set(doc.id, doc);
    return map;
  }, [docsQuery.data]);

  const detailId = detailJob?.id ?? "";
  const detailQuery = useQuery({
    queryKey: ["job", detailId],
    queryFn: () => api.getJob(detailId),
    enabled: detailId.length > 0,
  });

  const documentName = (documentId: string) =>
    jobDocumentLabel(docMap.get(documentId), documentId);

  function invalidateJobs() {
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    void queryClient.invalidateQueries({ queryKey: ["documents"] });
    void queryClient.invalidateQueries({ queryKey: ["document"] });
    void queryClient.invalidateQueries({ queryKey: ["stats"] });
  }

  const retryJobMutation = useMutation({
    mutationFn: (job: JobOut) => api.reprocessJob(job.id),
    onSuccess: (result, job) => {
      setDetailError(null);
      toast({
        title: "Job requeued",
        description: "A new reprocess job is queued for this document.",
        tone: "success",
      });
      if (detailJob?.id === job.id) setDetailJob(null);
      if (!hasJobFilters(filters)) {
        queryClient.setQueryData<JobList>(["jobs", params], (previous) => {
          if (!previous) return previous;
          const items = applyReprocessResult(previous.items, result);
          if (items === previous.items) return previous;
          return { ...previous, items, total: previous.total + 1 };
        });
      }
      invalidateJobs();
      void queryClient.invalidateQueries({ queryKey: ["job", job.id] });
    },
    onError: (error, job) => {
      const message = errorMessage(error);
      if (detailJob?.id === job.id) setDetailError(message);
      toast({ title: "Couldn't retry job", description: message, tone: "error" });
    },
  });

  const reprocessDocumentMutation = useMutation({
    mutationFn: (documentId: string) => api.reprocessDocument(documentId),
    onSuccess: () => {
      setDetailError(null);
      setDetailJob(null);
      toast({
        title: "Reprocessing queued",
        description: "The document will be processed again.",
        tone: "success",
      });
      invalidateJobs();
    },
    onError: (error) => {
      const message = errorMessage(error);
      setDetailError(message);
      toast({ title: "Couldn't reprocess document", description: message, tone: "error" });
    },
  });

  const bulkMutation = useMutation({
    mutationFn: () => api.reprocessFailedJobs(),
    onSuccess: (result) => {
      toast({
        title: reprocessFailedTitle(result.requeued),
        tone: result.requeued > 0 ? "success" : "info",
      });
      invalidateJobs();
    },
    onError: (error) => {
      toast({
        title: "Couldn't reprocess failed jobs",
        description: errorMessage(error),
        tone: "error",
      });
    },
  });

  function updateFilter(key: keyof JobFilters, value: string) {
    setFilters((previous) => ({ ...previous, [key]: value }));
    setOffset(0);
  }

  function clearFilters() {
    setFilters({ ...EMPTY_JOB_FILTERS });
    setOffset(0);
  }

  function openDetails(job: JobOut) {
    setDetailError(null);
    setDetailJob(job);
  }

  function closeDetails() {
    setDetailError(null);
    setDetailJob(null);
  }

  const items = jobsQuery.data?.items ?? [];
  const total = jobsQuery.data?.total ?? 0;
  const limit = jobsQuery.data?.limit ?? JOB_PAGE_SIZE;
  const currentOffset = jobsQuery.data?.offset ?? offset;
  const from = total === 0 ? 0 : currentOffset + 1;
  const to = Math.min(currentOffset + items.length, total);
  const activeDetail = detailQuery.data ?? detailJob;
  const now = Date.now();
  const filtered = hasJobFilters(filters);
  const retryingRowId = retryJobMutation.isPending
    ? retryJobMutation.variables?.id
    : undefined;

  return (
    <div data-testid="jobs-page" className="space-y-5">
      <PageHeader
        title="Jobs & failures"
        description="Processing jobs, retries and dead-letter items."
        actions={
          <Button
            data-testid="jobs-reprocess-all"
            loading={bulkMutation.isPending}
            loadingLabel="Requeuing…"
            leftIcon={<RefreshCw />}
            onClick={() => bulkMutation.mutate()}
          >
            Reprocess all failed
          </Button>
        }
      />

      <Card>
        <CardContent className="p-4 sm:p-5">
          <div className="flex flex-wrap items-end gap-3">
            <Field
              id="jobs-filter-status-field"
              label="Status"
              className="w-full sm:w-44"
            >
              <Select
                data-testid="jobs-filter-status"
                value={filters.status}
                onChange={(event) => updateFilter("status", event.target.value)}
              >
                {JOB_STATUS_OPTIONS.map((option) => (
                  <option key={option.value || "all"} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
            </Field>

            <Field id="jobs-filter-type-field" label="Job type" className="w-full sm:w-48">
              <Select
                data-testid="jobs-filter-type"
                value={filters.type}
                onChange={(event) => updateFilter("type", event.target.value)}
              >
                {JOB_TYPE_OPTIONS.map((option) => (
                  <option key={option.value || "all"} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
            </Field>

            <Field id="jobs-filter-queue-field" label="Queue" className="w-full sm:w-44">
              <Select
                data-testid="jobs-filter-queue"
                value={filters.queue}
                onChange={(event) => updateFilter("queue", event.target.value)}
              >
                {JOB_QUEUE_OPTIONS.map((option) => (
                  <option key={option.value || "all"} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
            </Field>

            {filtered ? (
              <Button
                variant="ghost"
                data-testid="jobs-clear-filters"
                onClick={clearFilters}
              >
                Clear filters
              </Button>
            ) : null}
          </div>
        </CardContent>
      </Card>

      {jobsQuery.isPending ? (
        <SkeletonTable rows={6} cols={8} label="Loading jobs" />
      ) : jobsQuery.isError ? (
        <Card data-testid="jobs-error">
          <ErrorState
            title="Couldn't load jobs"
            message={errorMessage(jobsQuery.error)}
            onRetry={() => {
              void jobsQuery.refetch();
            }}
          />
        </Card>
      ) : items.length === 0 ? (
        filtered ? (
          <Card data-testid="jobs-filtered-empty">
            <EmptyState
              icon={<RefreshCw />}
              title="No jobs match these filters"
              description="Clear the filters to see every processing job."
              action={
                <Button variant="secondary" onClick={clearFilters}>
                  Clear filters
                </Button>
              }
            />
          </Card>
        ) : (
          <Card data-testid="jobs-empty">
            <EmptyState
              icon={<Upload />}
              title="No jobs yet"
              description="Upload a document to create the first processing job."
              action={
                <Button leftIcon={<Upload />} onClick={() => navigate("/upload")}>
                  Upload a document
                </Button>
              }
            />
          </Card>
        )
      ) : (
        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
            <h2 className="text-[0.9375rem] font-semibold tracking-[-0.01em] text-text">
              Processing jobs
            </h2>
            <p
              role="status"
              aria-live="polite"
              className="tabular text-[0.8125rem] text-muted"
            >
              {jobsSummaryLine(items)}
            </p>
          </div>

          <div className="scrollbar-thin overflow-x-auto">
            <table data-testid="jobs-table" className="w-full min-w-[62rem] text-sm">
              <caption className="sr-only">
                Processing jobs with status, attempts, duration and retry actions
              </caption>
              <thead className="bg-raised/70 text-xs uppercase tracking-wide text-muted">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left">
                    Job
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    Document
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    Type
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    Status
                  </th>
                  <th scope="col" className="px-3 py-2 text-right">
                    Attempt
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    Queue
                  </th>
                  <th scope="col" className="px-3 py-2 text-right">
                    Duration
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    Queued
                  </th>
                  <th scope="col" className="px-3 py-2 text-left">
                    Error
                  </th>
                  <th scope="col" className="px-3 py-2 text-right">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody>
                {items.map((job) => (
                  <tr
                    key={job.id}
                    data-testid="jobs-row"
                    data-job-id={job.id}
                    data-job-status={job.status}
                    className="border-t border-border align-middle hover:bg-raised/60"
                  >
                    <td className="px-3 py-2">
                      <code className="text-xs text-muted" title={job.id}>
                        {shortJobId(job.id)}
                      </code>
                    </td>
                    <td className="px-3 py-2">
                      <Link
                        to={`/documents/${job.document_id}`}
                        className="text-sm font-medium"
                        title={documentName(job.document_id)}
                      >
                        {documentName(job.document_id)}
                      </Link>
                    </td>
                    <td className="px-3 py-2 text-[0.8125rem] text-text">
                      {jobTypeLabel(job.type)}
                    </td>
                    <td className="px-3 py-2">
                      <Badge tone={jobStatusTone(job.status)} icon={<JobStatusIcon status={job.status} />}>
                        {jobStatusLabel(job.status)}
                      </Badge>
                    </td>
                    <td className="tabular px-3 py-2 text-right text-[0.8125rem]">
                      {job.attempt} / {job.max_attempts}
                    </td>
                    <td className="px-3 py-2">
                      <code className="text-xs text-muted">{job.queue}</code>
                    </td>
                    <td className="tabular px-3 py-2 text-right text-[0.8125rem]">
                      {jobDurationLabel(job, now)}
                    </td>
                    <td className="px-3 py-2 text-[0.8125rem] text-muted">
                      {fmtDateTime(job.queued_at)}
                    </td>
                    <td className="px-3 py-2 text-[0.8125rem] text-muted">
                      {job.error_code ? (
                        <code className="text-xs">{job.error_code}</code>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex items-center justify-end gap-1.5">
                        {job.status === "failed" ? (
                          <Button
                            size="sm"
                            variant="secondary"
                            data-testid="jobs-row-retry"
                            loading={retryingRowId === job.id}
                            loadingLabel="Retrying…"
                            onClick={() => retryJobMutation.mutate(job)}
                          >
                            Retry job
                          </Button>
                        ) : null}
                        <Button
                          size="sm"
                          variant="ghost"
                          data-testid="jobs-row-details"
                          leftIcon={<Eye />}
                          onClick={() => openDetails(job)}
                        >
                          Details
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {total > limit ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-4 py-3">
              <p className="tabular text-[0.8125rem] text-muted">
                Showing {from}–{to} of {fmtNumber(total)}
              </p>
              <div className="flex items-center gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="jobs-prev"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - limit))}
                >
                  Previous page
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="jobs-next"
                  disabled={offset + limit >= total}
                  onClick={() => setOffset(offset + limit)}
                >
                  Next page
                </Button>
              </div>
            </div>
          ) : null}
        </Card>
      )}

      <Dialog
        open={Boolean(detailJob)}
        onClose={closeDetails}
        title="Job details"
        description={
          activeDetail
            ? `${jobTypeLabel(activeDetail.type)} · ${documentName(activeDetail.document_id)}`
            : undefined
        }
        size="lg"
        footer={
          <>
            <Button
              variant="secondary"
              data-testid="job-detail-close"
              onClick={closeDetails}
            >
              Close
            </Button>
            {activeDetail?.status === "failed" ? (
              <>
                <Button
                  variant="secondary"
                  data-testid="job-reprocess-document"
                  loading={reprocessDocumentMutation.isPending}
                  loadingLabel="Requeuing…"
                  onClick={() => reprocessDocumentMutation.mutate(activeDetail.document_id)}
                >
                  Reprocess document
                </Button>
                <Button
                  data-testid="job-retry"
                  loading={
                    retryJobMutation.isPending &&
                    retryJobMutation.variables?.id === activeDetail.id
                  }
                  loadingLabel="Retrying…"
                  onClick={() => retryJobMutation.mutate(activeDetail)}
                >
                  Retry job
                </Button>
              </>
            ) : null}
          </>
        }
      >
        {activeDetail ? (
          <div data-testid="job-detail" className="space-y-4">
            {detailQuery.isFetching ? (
              <p role="status" className="text-xs text-muted">
                Refreshing job details…
              </p>
            ) : null}
            {detailError ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border border-danger/35 bg-danger-soft px-3 py-2 text-[0.8125rem] leading-5 text-danger-strong"
              >
                <AlertCircle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{detailError}</span>
              </div>
            ) : null}

            <dl className="grid gap-x-4 gap-y-3 sm:grid-cols-[10rem_minmax(0,1fr)]">
              <DetailRow label="Job ID">
                <code className="break-all text-xs">{activeDetail.id}</code>
              </DetailRow>
              <DetailRow label="Document">
                <Link
                  to={`/documents/${activeDetail.document_id}`}
                  className="font-medium"
                >
                  {documentName(activeDetail.document_id)}
                </Link>
                <span className="mt-0.5 block break-all text-xs text-muted">
                  <code>{activeDetail.document_id}</code>
                </span>
              </DetailRow>
              <DetailRow label="Type">{jobTypeLabel(activeDetail.type)}</DetailRow>
              <DetailRow label="Status">
                <Badge
                  tone={jobStatusTone(activeDetail.status)}
                  icon={<JobStatusIcon status={activeDetail.status} />}
                >
                  {jobStatusLabel(activeDetail.status)}
                </Badge>
              </DetailRow>
              <DetailRow label="Attempt">
                <span className="tabular">
                  {activeDetail.attempt} / {activeDetail.max_attempts}
                </span>
              </DetailRow>
              <DetailRow label="Queue">
                <code className="text-xs">{activeDetail.queue}</code>
              </DetailRow>
              <DetailRow label="Worker">
                {activeDetail.worker ? (
                  <code className="break-all text-xs">{activeDetail.worker}</code>
                ) : (
                  "—"
                )}
              </DetailRow>
              <DetailRow label="Error code">
                {activeDetail.error_code ? (
                  <code className="text-xs">{activeDetail.error_code}</code>
                ) : (
                  "—"
                )}
              </DetailRow>
              <DetailRow label="Error message">
                {activeDetail.error_message ? (
                  <pre className="whitespace-pre-wrap break-words rounded-md border border-border bg-raised p-2 font-mono text-xs leading-5 text-text">
                    {activeDetail.error_message}
                  </pre>
                ) : (
                  "—"
                )}
              </DetailRow>
              <DetailRow label="Queued">{fmtDateTime(activeDetail.queued_at)}</DetailRow>
              <DetailRow label="Started">{fmtDateTime(activeDetail.started_at)}</DetailRow>
              <DetailRow label="Finished">{fmtDateTime(activeDetail.finished_at)}</DetailRow>
              <DetailRow label="Duration">{jobDurationLabel(activeDetail, now)}</DetailRow>
            </dl>
          </div>
        ) : null}
      </Dialog>
    </div>
  );
}

function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-xs font-semibold uppercase tracking-[0.1em] text-muted sm:pt-0.5">
        {label}
      </dt>
      <dd className="min-w-0 text-sm leading-6 text-text">{children}</dd>
    </>
  );
}

function JobStatusIcon({ status }: { status: string }) {
  const key = status.trim().toLowerCase();
  if (key === "succeeded" || key === "success" || key === "completed") {
    return <CheckCircle2 />;
  }
  if (key === "failed") return <XCircle />;
  if (
    key === "processing" ||
    key === "running" ||
    key === "started" ||
    key === "retrying"
  ) {
    return <LoaderCircle className="motion-safe:animate-spin" />;
  }
  if (key === "cancelled" || key === "canceled") return <CircleSlash />;
  return <Clock />;
}
