import { Fragment, useMemo, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Info,
  Moon,
  Sun,
  XCircle,
} from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { useApi } from "../data/DataContext";
import { IS_DEMO } from "../data/mode";
import { errorMessage } from "../lib/api-error";
import { useTheme, type Theme } from "../theme";
import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  ErrorState,
  PageHeader,
  Skeleton,
  cn,
} from "../components/ui";
import type { ReadyOut } from "../types";
import { displayModeLabel, flattenSystemInfo } from "./settings/helpers";

export default function SettingsPage() {
  const api = useApi();
  const { user, isStub } = useAuth();
  const { theme, setTheme } = useTheme();

  const systemQuery = useQuery({
    queryKey: ["system-info"],
    queryFn: () => api.getSystemInfo(),
  });
  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: () => api.health(),
  });
  const readyQuery = useQuery({
    queryKey: ["ready"],
    queryFn: () => api.ready(),
  });

  const groups = useMemo(
    () => (systemQuery.data ? flattenSystemInfo(systemQuery.data) : []),
    [systemQuery.data],
  );

  const modeLabel = displayModeLabel(IS_DEMO);
  const sessionLabel =
    isStub || user?.isStub ? "Preview placeholder sign-in" : "Signed in";

  return (
    <div data-testid="settings-page">
      <PageHeader
        title="Settings"
        description="Models, thresholds, limits and workspace preferences."
      />

      <div className="max-w-4xl space-y-6">
        <Card data-testid="system-info">
          <CardHeader
            title="System & models"
            description="Runtime configuration reported by the local service. Read-only."
          />
          {systemQuery.isPending ? (
            <CardContent className="space-y-5">
              <div role="status" aria-live="polite" className="space-y-3">
                <span className="sr-only">Loading system information…</span>
                <Skeleton className="h-6 w-52" />
                <Skeleton className="h-4 w-full max-w-md" />
                <Skeleton className="h-4 w-full max-w-sm" />
              </div>
              <div className="space-y-3">
                <Skeleton className="h-4 w-32" />
                {[0, 1, 2, 3].map((index) => (
                  <div key={index} className="grid gap-2 sm:grid-cols-[15rem_minmax(0,1fr)]">
                    <Skeleton className="h-4 w-40" />
                    <Skeleton className="h-4 w-56 max-w-full" />
                  </div>
                ))}
              </div>
            </CardContent>
          ) : systemQuery.isError ? (
            <div data-testid="settings-error">
              <ErrorState
                title="Couldn't load system information"
                message={errorMessage(systemQuery.error)}
                onRetry={() => {
                  void systemQuery.refetch();
                }}
              />
            </div>
          ) : (
            <CardContent className="space-y-6">
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-border bg-raised/50 px-3 py-2.5">
                <ServiceHealthBadge
                  isPending={healthQuery.isPending}
                  isError={healthQuery.isError}
                  label={
                    healthQuery.data
                      ? healthQuery.data.status === "ok"
                        ? "Service healthy"
                        : `Service ${healthQuery.data.status}`
                      : "Service health"
                  }
                  detail={
                    healthQuery.data
                      ? `${healthQuery.data.service} v${healthQuery.data.version}`
                      : undefined
                  }
                />
                <span className="hidden h-5 w-px bg-border sm:block" aria-hidden="true" />
                <ReadyBadge
                  isPending={readyQuery.isPending}
                  isError={readyQuery.isError}
                  data={readyQuery.data}
                />
              </div>

              {groups.map((group) => (
                <section key={group.id} aria-labelledby={`settings-group-${group.id}`}>
                  <h3
                    id={`settings-group-${group.id}`}
                    className="text-xs font-semibold uppercase tracking-[0.12em] text-muted"
                  >
                    {group.title}
                  </h3>
                  <dl className="mt-2 grid gap-x-6 gap-y-2 sm:grid-cols-[minmax(0,15rem)_minmax(0,1fr)]">
                    {group.rows.map((row) => (
                      <Fragment key={row.key}>
                        <dt className="text-[0.8125rem] leading-6 text-muted">
                          {row.label}
                        </dt>
                        <dd
                          className={cn(
                            "min-w-0 break-words text-sm leading-6 text-text",
                            row.mono && "font-mono text-[0.8125rem]",
                          )}
                        >
                          {row.value}
                        </dd>
                      </Fragment>
                    ))}
                  </dl>
                </section>
              ))}
            </CardContent>
          )}
        </Card>

        <Card data-testid="tokens-placeholder">
          <CardHeader
            title="Sign-in & API tokens"
            description="How this preview signs you in, and when real tokens arrive."
          />
          <CardContent className="space-y-4">
            <div
              role="note"
              className="flex items-start gap-3 rounded-xl border border-info/30 bg-info-soft p-3.5 text-[0.8125rem] leading-5 text-info-strong"
            >
              <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
              <p>
                API tokens and JWT sign-in arrive in the final hardening phase (Plan 6). This
                preview uses a local placeholder sign-in; token endpoints are not enabled yet.
              </p>
            </div>

            <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)]">
              <dt className="text-[0.8125rem] leading-6 text-muted">Signed in as</dt>
              <dd className="text-sm leading-6 text-text">{user?.email ?? "Not signed in"}</dd>
              <dt className="text-[0.8125rem] leading-6 text-muted">Session type</dt>
              <dd className="text-sm leading-6 text-text">{sessionLabel}</dd>
              <dt className="text-[0.8125rem] leading-6 text-muted">Data source</dt>
              <dd className="text-sm leading-6 text-text">{modeLabel}</dd>
              {systemQuery.data?.auth?.note ? (
                <>
                  <dt className="text-[0.8125rem] leading-6 text-muted">Roadmap note</dt>
                  <dd className="text-sm leading-6 text-text">{systemQuery.data.auth.note}</dd>
                </>
              ) : null}
            </dl>

            <p className="text-xs leading-5 text-muted">
              Your current sign-in is a preview placeholder stored in this browser and is not a
              security boundary.
            </p>
          </CardContent>
        </Card>

        <Card data-testid="appearance-section">
          <CardHeader
            title="Appearance"
            description="Choose how LedgerLens looks in this browser."
          />
          <CardContent className="space-y-5">
            <div role="group" aria-label="Theme" className="space-y-2">
              <p className="text-sm font-medium leading-5 text-text">Theme</p>
              <div className="flex flex-wrap gap-2">
                <ThemeOptionButton
                  option="light"
                  current={theme}
                  label="Light"
                  testId="settings-theme-light"
                  icon={<Sun />}
                  onSelect={setTheme}
                />
                <ThemeOptionButton
                  option="dark"
                  current={theme}
                  label="Dark"
                  testId="settings-theme-dark"
                  icon={<Moon />}
                  onSelect={setTheme}
                />
              </div>
              <p className="text-[0.8125rem] leading-5 text-muted">Stored in this browser.</p>
            </div>

            <dl className="grid gap-x-6 gap-y-2 border-t border-border pt-4 sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)]">
              <dt className="text-[0.8125rem] leading-6 text-muted">Display mode</dt>
              <dd className="text-sm leading-6 text-text">{modeLabel}</dd>
            </dl>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

interface ThemeOptionButtonProps {
  option: Theme;
  current: Theme;
  label: string;
  testId: string;
  icon: ReactNode;
  onSelect: (theme: Theme) => void;
}

function ThemeOptionButton({
  option,
  current,
  label,
  testId,
  icon,
  onSelect,
}: ThemeOptionButtonProps) {
  const selected = current === option;
  return (
    <button
      type="button"
      data-testid={testId}
      aria-pressed={selected}
      onClick={() => onSelect(option)}
      className={cn(
        "focus-ring inline-flex min-h-11 items-center gap-2 rounded-lg border px-4 text-sm font-medium transition-colors [&_svg]:size-4",
        selected
          ? "border-accent bg-accent-soft text-accent-strong shadow-xs"
          : "border-border bg-surface text-text hover:bg-raised",
      )}
    >
      <span aria-hidden="true" className="inline-flex shrink-0 items-center">
        {icon}
      </span>
      <span>{label}</span>
      {selected ? (
        <span className="inline-flex items-center gap-1 text-xs font-normal">
          <Check aria-hidden="true" className="h-3.5 w-3.5" />
          <span className="sr-only">(selected)</span>
        </span>
      ) : null}
    </button>
  );
}

function ServiceHealthBadge({
  isPending,
  isError,
  label,
  detail,
}: {
  isPending: boolean;
  isError: boolean;
  label: string;
  detail?: string;
}) {
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      {isPending ? (
        <Badge tone="neutral">Checking service…</Badge>
      ) : isError ? (
        <Badge tone="danger" icon={<XCircle />}>
          Service unavailable
        </Badge>
      ) : (
        <Badge tone="success" icon={<CheckCircle2 />}>
          {label}
        </Badge>
      )}
      {detail ? <span className="text-xs text-muted">{detail}</span> : null}
    </span>
  );
}

function readinessSummary(data: ReadyOut): { label: string; healthy: boolean } {
  if (data.status === "ready") return { label: "Ready", healthy: true };
  const failing = Object.entries(data.checks ?? {})
    .filter(([, ok]) => !ok)
    .map(([name]) => name);
  if (failing.length > 0) {
    return { label: `Not ready — ${failing.join(", ")} unavailable`, healthy: false };
  }
  return { label: "Not ready", healthy: false };
}

function ReadyBadge({
  isPending,
  isError,
  data,
}: {
  isPending: boolean;
  isError: boolean;
  data: ReadyOut | undefined;
}) {
  if (isPending) return <Badge tone="neutral">Checking readiness…</Badge>;
  if (isError || !data) {
    return (
      <Badge tone="warning" icon={<AlertTriangle />}>
        Readiness unavailable
      </Badge>
    );
  }
  const summary = readinessSummary(data);
  return (
    <Badge
      tone={summary.healthy ? "success" : "warning"}
      icon={summary.healthy ? <CheckCircle2 /> : <AlertTriangle />}
    >
      {summary.label}
    </Badge>
  );
}
