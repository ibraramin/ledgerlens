import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Eye,
  FileText,
  ListChecks,
  Search,
  Server,
  ShieldCheck,
  Upload,
  XCircle,
} from "lucide-react";
import {
  Card,
  CardContent,
  CardHeader,
  EmptyState,
  ErrorState,
  PageHeader,
  Skeleton,
  SkeletonTable,
  SkeletonText,
  StatusBadge,
} from "../components/ui";
import { useApi } from "../data/DataContext";
import { errorMessage } from "../lib/api-error";
import {
  fmtDate,
  fmtDateTime,
  fmtMoney,
  fmtNumber,
  fmtPercent,
  pluralize,
} from "../lib/format";
import type {
  DocumentList,
  DocumentListParams,
  DocumentSummary,
  HealthOut,
  ReadyOut,
  StatsOverview,
  SystemInfo,
} from "../types";
import { FindingsChart, VolumeChart } from "./dashboard/Charts";
import { LinkButton } from "./dashboard/LinkButton";
import {
  buildKpis,
  buildSecondaryMetrics,
  buildSeveritySeries,
  buildStatusCounts,
  buildVolumeSeries,
  formatSupplierTotal,
  systemHealthState,
  topSuppliers,
  type KpiModel,
  type SystemHealthOverall,
} from "./dashboard/helpers";

const RECENT_DOCS_PARAMS: DocumentListParams = {
  limit: 5,
  sort: "created_at",
  order: "desc",
};

interface OnboardingStep {
  number: number;
  title: string;
  description: string;
  cta: string;
  to: string;
  icon: ReactNode;
  secondary?: { label: string; to: string };
}

const ONBOARDING_STEPS: OnboardingStep[] = [
  {
    number: 1,
    title: "Upload documents",
    description:
      "Drop in invoice PDFs, scans or spreadsheets — files are processed on this machine.",
    cta: "Upload documents",
    to: "/upload",
    icon: <Upload className="h-4 w-4" />,
  },
  {
    number: 2,
    title: "Review findings",
    description:
      "Check low-confidence fields and rule warnings, then approve the invoice.",
    cta: "Open review queue",
    to: "/review",
    icon: <Eye className="h-4 w-4" />,
  },
  {
    number: 3,
    title: "Reconcile & search",
    description:
      "Match related invoices and find any record by supplier, invoice number or text.",
    cta: "Search documents",
    to: "/search",
    icon: <Search className="h-4 w-4" />,
    secondary: { label: "Reconcile documents", to: "/reconcile" },
  },
];

function InlineError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-muted">
      <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0 text-warning" />
      <span>{message}</span>
      <button
        type="button"
        onClick={onRetry}
        className="inline-flex min-h-6 items-center rounded font-medium text-accent underline underline-offset-4 focus-ring"
      >
        Try again
      </button>
    </div>
  );
}

function KpiCard({ kpi }: { kpi: KpiModel }) {
  return (
    <Link to={kpi.to} data-testid={kpi.testId} className="group block rounded-xl no-underline focus-ring">
      <Card className="h-full transition-colors duration-150 group-hover:border-accent/50 group-hover:bg-raised/50">
        <CardContent className="flex h-full flex-col p-5">
          <p className="text-sm font-medium text-muted">{kpi.label}</p>
          <p className="mt-1 text-3xl font-semibold leading-tight tracking-[-0.02em] tabular text-text">
            {kpi.value}
          </p>
          <p className="mt-1.5 text-xs leading-5 text-muted">{kpi.helper}</p>
        </CardContent>
      </Card>
    </Link>
  );
}

function SummarySkeleton() {
  return (
    <div role="status" aria-live="polite" className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <Card key={index}>
            <CardContent className="space-y-3 p-5">
              <Skeleton className="h-3 w-24" />
              <Skeleton className="h-8 w-16" />
              <Skeleton className="h-3 w-40" />
            </CardContent>
          </Card>
        ))}
      </div>
      <Card>
        <CardContent>
          <SkeletonText lines={2} />
        </CardContent>
      </Card>
      <span className="sr-only">Loading dashboard summary…</span>
    </div>
  );
}

function SecondaryMetrics({ stats }: { stats: StatsOverview }) {
  const metrics = buildSecondaryMetrics(stats);
  const statusCounts = buildStatusCounts(stats);
  return (
    <Card>
      <CardContent className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <dl className="grid flex-1 grid-cols-2 gap-x-8 gap-y-3 sm:grid-cols-4">
          {metrics.map((metric) => (
            <div key={metric.key}>
              <dt className="text-xs text-muted">{metric.label}</dt>
              <dd className="mt-0.5 text-sm font-medium tabular text-text">{metric.value}</dd>
            </div>
          ))}
        </dl>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-border pt-3 text-xs text-muted lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
          {statusCounts.map((row) => (
            <span key={row.key} className="inline-flex items-baseline gap-1.5">
              <span className="font-medium tabular text-text">{fmtNumber(row.count)}</span>
              {row.label.toLowerCase()}
            </span>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function OnboardingCard() {
  return (
    <Card data-testid="dashboard-empty-state">
      <CardHeader
        title="Get started in three steps"
        description="No documents yet. Here is the shortest path from a PDF to a checked, searchable record."
        icon={<ListChecks />}
      />
      <CardContent>
        <ol className="grid gap-4 lg:grid-cols-3">
          {ONBOARDING_STEPS.map((step) => (
            <li
              key={step.number}
              className="flex h-full flex-col rounded-lg border border-border bg-raised/40 p-4"
            >
              <div className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent-strong"
                >
                  {step.number}
                </span>
                <span aria-hidden="true" className="text-muted [&_svg]:h-4 [&_svg]:w-4">
                  {step.icon}
                </span>
                <h3 className="text-sm font-semibold text-text">{step.title}</h3>
              </div>
              <p className="mt-1.5 flex-1 text-sm leading-6 text-muted">{step.description}</p>
              <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1">
                <Link
                  to={step.to}
                  className="inline-flex min-h-6 items-center gap-1 text-sm font-medium text-accent underline-offset-4 hover:underline"
                >
                  {step.cta}
                  <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                </Link>
                {step.secondary ? (
                  <Link
                    to={step.secondary.to}
                    className="inline-flex min-h-6 items-center text-sm font-medium text-accent underline-offset-4 hover:underline"
                  >
                    {step.secondary.label}
                  </Link>
                ) : null}
              </div>
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  );
}

function documentIdentity(doc: DocumentSummary): { primary: string; secondary: string | null } {
  const supplier = doc.supplier_name?.trim();
  const filename = doc.filename || doc.original_filename;
  const primary = supplier || filename || "Untitled document";
  const parts: string[] = [];
  if (doc.invoice_number) parts.push(`Invoice ${doc.invoice_number}`);
  if (supplier && filename) parts.push(filename);
  return { primary, secondary: parts.length > 0 ? parts.join(" · ") : null };
}

interface RecentDocumentsCardProps {
  data: DocumentList | undefined;
  isPending: boolean;
  isError: boolean;
  error: unknown;
  onRetry: () => void;
}

function RecentDocumentsCard({
  data,
  isPending,
  isError,
  error,
  onRetry,
}: RecentDocumentsCardProps) {
  const items = data?.items ?? [];
  return (
    <Card data-testid="dashboard-recent-documents" className="lg:col-span-2">
      <CardHeader
        title="Recent documents"
        description="The last 5 documents added to your library."
        icon={<FileText />}
        actions={
          <Link
            to="/documents"
            data-testid="dashboard-view-all"
            className="inline-flex min-h-6 items-center gap-1 text-sm font-medium text-accent underline-offset-4 hover:underline"
          >
            View all documents
            <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
          </Link>
        }
      />
      <CardContent className={items.length === 0 && !isPending && !isError ? "p-0" : "p-4"}>
        {isPending ? (
          <SkeletonTable rows={5} cols={4} label="Loading recent documents" />
        ) : isError ? (
          <InlineError
            message={`Couldn't load recent documents. ${errorMessage(error)}`}
            onRetry={onRetry}
          />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<FileText />}
            title="No documents yet"
            description="Upload your first invoice or receipt to see it here."
            action={
              <LinkButton to="/upload" size="sm">
                Upload documents
              </LinkButton>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <caption className="sr-only">The 5 most recently added documents</caption>
              <thead>
                <tr className="border-b border-border text-left text-xs font-medium text-muted">
                  <th scope="col" className="px-4 py-2.5">
                    Document
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    Status
                  </th>
                  <th scope="col" className="px-4 py-2.5 text-right">
                    Total
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    Added
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {items.map((doc) => {
                  const identity = documentIdentity(doc);
                  return (
                    <tr key={doc.id}>
                      <td className="px-4 py-3">
                        <Link
                          to={`/documents/${doc.id}`}
                          className="font-medium text-text no-underline underline-offset-4 hover:text-accent hover:underline"
                        >
                          {identity.primary}
                        </Link>
                        {identity.secondary ? (
                          <p className="mt-0.5 text-xs text-muted">{identity.secondary}</p>
                        ) : null}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge
                          status={doc.status}
                          reviewStatus={doc.review_status}
                          needsReview={doc.needs_review}
                          isNearDuplicate={doc.is_near_duplicate}
                        />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-right tabular text-text">
                        {fmtMoney(doc.total, doc.currency)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-muted">
                        {fmtDate(doc.created_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function HealthIcon({ overall }: { overall: SystemHealthOverall }) {
  if (overall === "healthy") {
    return <CheckCircle2 aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-success" />;
  }
  if (overall === "degraded") {
    return <AlertTriangle aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-warning" />;
  }
  return <XCircle aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-danger" />;
}

function SystemRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-2">
      <dt className="shrink-0 text-xs text-muted">{label}</dt>
      <dd className="min-w-0 text-right text-sm font-medium text-text">{value}</dd>
    </div>
  );
}

function SystemModelValue({ text }: { text: string }) {
  return (
    <span
      className="block min-w-0 truncate font-mono text-xs leading-5 text-text"
      title={text}
    >
      {text}
    </span>
  );
}

interface SystemStatusCardProps {
  health: HealthOut | undefined;
  ready: ReadyOut | undefined;
  isPending: boolean;
  stats: StatsOverview | undefined;
  statsFailed: boolean;
  systemInfo: SystemInfo | undefined;
  systemInfoFailed: boolean;
  onRetrySystemInfo: () => void;
  generatedAt: string | undefined;
  healthUpdatedAt: number;
}

function SystemStatusCard({
  health,
  ready,
  isPending,
  stats,
  statsFailed,
  systemInfo,
  systemInfoFailed,
  onRetrySystemInfo,
  generatedAt,
  healthUpdatedAt,
}: SystemStatusCardProps) {
  const state = systemHealthState(health, ready);
  const checkedAt =
    generatedAt ?? (healthUpdatedAt > 0 ? new Date(healthUpdatedAt).toISOString() : null);
  const dbText =
    state.databaseReady === true
      ? "Ready"
      : state.databaseReady === false
        ? "Not ready"
        : "Unavailable";
  const unavailableText = "Unavailable";
  const loadingText = "Loading…";
  const extractionValue: ReactNode = systemInfo ? (
    <SystemModelValue
      text={`${systemInfo.extraction_mode} · ${systemInfo.llm_model}`}
    />
  ) : systemInfoFailed ? (
    unavailableText
  ) : (
    loadingText
  );
  const embeddingsValue: ReactNode = systemInfo ? (
    <SystemModelValue
      text={`${systemInfo.embeddings.provider} · ${systemInfo.embeddings.model}`}
    />
  ) : systemInfoFailed ? (
    unavailableText
  ) : (
    loadingText
  );
  const rerankerValue: ReactNode = systemInfo ? (
    <SystemModelValue
      text={`${systemInfo.reranker.provider} · ${systemInfo.reranker.model}`}
    />
  ) : systemInfoFailed ? (
    unavailableText
  ) : (
    loadingText
  );
  const thresholdValue = systemInfo
    ? fmtPercent(systemInfo.validation_thresholds.low_confidence)
    : systemInfoFailed
      ? unavailableText
      : loadingText;
  const queueValue = stats
    ? fmtNumber(stats.queue_depth)
    : statsFailed
      ? unavailableText
      : loadingText;

  return (
    <Card data-testid="dashboard-system-status">
      <CardHeader
        title="System status"
        description="Local service, models and thresholds."
        icon={<Server />}
      />
      <CardContent className="space-y-4">
        {isPending ? (
          <div role="status" aria-live="polite" className="space-y-3">
            <Skeleton className="h-5 w-28" />
            <SkeletonText lines={2} />
            <SkeletonText lines={5} />
            <span className="sr-only">Checking system status…</span>
          </div>
        ) : (
          <>
            <div className="flex items-start gap-2">
              <HealthIcon overall={state.overall} />
              <div className="min-w-0">
                <p className="text-base font-semibold tracking-[-0.01em] text-text">
                  {state.label}
                </p>
                <p className="mt-0.5 text-sm leading-5 text-muted">{state.description}</p>
                {checkedAt ? (
                  <p className="mt-1 text-xs text-muted">Checked {fmtDateTime(checkedAt)}</p>
                ) : null}
              </div>
            </div>

            <dl className="divide-y divide-border border-t border-border text-sm">
              <SystemRow label="Database" value={dbText} />
              <SystemRow label="Queue depth" value={queueValue} />
              <SystemRow label="Extraction mode and model" value={extractionValue} />
              <SystemRow label="Search embeddings" value={embeddingsValue} />
              <SystemRow label="Search reranker" value={rerankerValue} />
              <SystemRow label="Low-confidence threshold" value={thresholdValue} />
            </dl>

            {systemInfoFailed ? (
              <InlineError
                message="System details are unavailable."
                onRetry={onRetrySystemInfo}
              />
            ) : null}
          </>
        )}

        <Link
          to="/settings"
          className="inline-flex min-h-6 items-center gap-1 text-sm font-medium text-accent underline-offset-4 hover:underline"
        >
          Open settings
          <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
        </Link>
      </CardContent>
    </Card>
  );
}

function TopSuppliersCard({
  stats,
  isPending,
  isError,
  onRetry,
}: {
  stats: StatsOverview | undefined;
  isPending: boolean;
  isError: boolean;
  onRetry: () => void;
}) {
  const suppliers = topSuppliers(stats, 5);
  return (
    <Card>
      <CardHeader
        title="Top suppliers"
        description="Largest totals in your library. Totals are not currency-converted."
      />
      <CardContent>
        {isPending ? (
          <SkeletonText lines={5} />
        ) : isError ? (
          <InlineError message="Couldn't load top suppliers." onRetry={onRetry} />
        ) : suppliers.length === 0 ? (
          <p className="text-sm text-muted">
            No supplier totals yet. Upload invoices to see your largest suppliers.
          </p>
        ) : (
          <div>
            <div className="flex items-center justify-between gap-3 border-b border-border pb-1.5 text-xs font-medium text-muted">
              <span>Supplier</span>
              <span>Total value</span>
            </div>
            <ul className="divide-y divide-border">
              {suppliers.map((supplier, index) => (
                <li
                  key={`${supplier.supplier}-${index}`}
                  className="flex items-center justify-between gap-3 py-2.5 last:pb-0"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-text" title={supplier.supplier}>
                      {supplier.supplier}
                    </p>
                    <p className="text-xs text-muted">
                      {pluralize(supplier.documents, "document")}
                    </p>
                  </div>
                  <p className="shrink-0 text-right text-sm font-medium tabular text-text">
                    {formatSupplierTotal(supplier.total)}
                  </p>
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default function DashboardPage() {
  const api = useApi();

  const overviewQuery = useQuery({
    queryKey: ["stats", "overview"],
    queryFn: () => api.getStatsOverview(),
  });
  const timeseriesQuery = useQuery({
    queryKey: ["stats", "timeseries", 14],
    queryFn: () => api.getStatsTimeseries(14),
  });
  const recentQuery = useQuery({
    queryKey: ["documents", RECENT_DOCS_PARAMS],
    queryFn: () => api.listDocuments(RECENT_DOCS_PARAMS),
  });
  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: () => api.health(),
  });
  const readyQuery = useQuery({
    queryKey: ["ready"],
    queryFn: () => api.ready(),
  });
  const systemInfoQuery = useQuery({
    queryKey: ["system-info"],
    queryFn: () => api.getSystemInfo(),
  });

  const stats = overviewQuery.data;
  const isFirstRun = stats !== undefined && stats.total_documents === 0;
  const kpis = stats ? buildKpis(stats) : [];
  const refetchOverview = () => {
    void overviewQuery.refetch();
  };

  return (
    <div data-testid="dashboard-page">
      <div data-testid="dashboard-intro">
        <PageHeader
          title="Dashboard"
          description="Turns invoice PDFs into checked, searchable records — locally."
          actions={
            <>
              <LinkButton to="/upload" leftIcon={<Upload />}>
                Upload documents
              </LinkButton>
              <LinkButton to="/search" variant="secondary" leftIcon={<Search />}>
                Search documents
              </LinkButton>
            </>
          }
        />
      </div>

      <div className="space-y-6">
        {isFirstRun ? <OnboardingCard /> : null}

        {overviewQuery.isPending ? (
          <SummarySkeleton />
        ) : overviewQuery.isError ? (
          <Card>
            <ErrorState
              title="Couldn't load your dashboard"
              message={errorMessage(overviewQuery.error)}
              onRetry={refetchOverview}
            />
          </Card>
        ) : stats ? (
          <>
            <section aria-label="Key figures" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {kpis.map((kpi) => (
                <KpiCard key={kpi.key} kpi={kpi} />
              ))}
            </section>
            <SecondaryMetrics stats={stats} />
          </>
        ) : null}

        <div className="grid gap-6 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader
              title="Document volume"
              description="Documents received, completed and failed per day over the last 14 days."
              icon={<BarChart3 />}
            />
            <CardContent>
              {timeseriesQuery.isPending ? (
                <div role="status" aria-live="polite">
                  <Skeleton className="h-[240px] w-full" />
                  <span className="sr-only">Loading document volume…</span>
                </div>
              ) : timeseriesQuery.isError ? (
                <InlineError
                  message="Couldn't load document volume."
                  onRetry={() => {
                    void timeseriesQuery.refetch();
                  }}
                />
              ) : (
                <VolumeChart series={buildVolumeSeries(timeseriesQuery.data?.points, 14)} />
              )}
            </CardContent>
          </Card>

          <div className="space-y-6">
            <Card>
              <CardHeader
                title="Open findings"
                description="Checks that still need attention, by severity."
                icon={<ShieldCheck />}
              />
              <CardContent>
                {overviewQuery.isPending ? (
                  <Skeleton className="h-[168px] w-full" />
                ) : overviewQuery.isError || !stats ? (
                  <InlineError
                    message="Couldn't load the findings summary."
                    onRetry={refetchOverview}
                  />
                ) : (
                  <FindingsChart series={buildSeveritySeries(stats)} />
                )}
              </CardContent>
            </Card>

            <TopSuppliersCard
              stats={stats}
              isPending={overviewQuery.isPending}
              isError={overviewQuery.isError}
              onRetry={refetchOverview}
            />
          </div>
        </div>

        <div className="grid gap-6 lg:grid-cols-3">
          <RecentDocumentsCard
            data={recentQuery.data}
            isPending={recentQuery.isPending}
            isError={recentQuery.isError}
            error={recentQuery.error}
            onRetry={() => {
              void recentQuery.refetch();
            }}
          />
          <SystemStatusCard
            health={healthQuery.data}
            ready={readyQuery.data}
            isPending={healthQuery.isPending || readyQuery.isPending}
            stats={stats}
            statsFailed={overviewQuery.isError}
            systemInfo={systemInfoQuery.data}
            systemInfoFailed={systemInfoQuery.isError}
            onRetrySystemInfo={() => {
              void systemInfoQuery.refetch();
            }}
            generatedAt={stats?.generated_at}
            healthUpdatedAt={healthQuery.dataUpdatedAt}
          />
        </div>
      </div>
    </div>
  );
}
