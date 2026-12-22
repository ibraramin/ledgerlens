import { useQuery } from "@tanstack/react-query";
import { Badge, ErrorState, Skeleton } from "../../components/ui";
import { useApi } from "../../data/DataContext";
import { errorMessage } from "../../lib/api-error";
import { fmtDateTime, fmtDurationMs } from "../../lib/format";
import type { EventOut, VersionOut } from "../../types";
import { humanizeEventType } from "./helpers";

function sortVersions(versions: VersionOut[]): VersionOut[] {
  return [...versions].sort((left, right) => right.version - left.version);
}

function sortEvents(events: EventOut[]): EventOut[] {
  return [...events].sort((left, right) => {
    const leftTime = Date.parse(left.at);
    const rightTime = Date.parse(right.at);
    if (!Number.isNaN(leftTime) && !Number.isNaN(rightTime) && rightTime !== leftTime) {
      return rightTime - leftTime;
    }
    return right.id - left.id;
  });
}

function hasDetail(detail: unknown): detail is Record<string, unknown> {
  return typeof detail === "object" && detail !== null && !Array.isArray(detail) && Object.keys(detail).length > 0;
}

export interface HistoryPanelProps {
  documentId: string;
}

/** Extraction versions + audit events, newest first. Fetches when mounted (History tab active). */
export function HistoryPanel({ documentId }: HistoryPanelProps) {
  const api = useApi();
  const query = useQuery({
    queryKey: ["document-history", documentId],
    queryFn: () => api.getDocumentHistory(documentId),
  });

  if (query.isPending) {
    return (
      <div data-testid="history-loading" role="status" aria-live="polite" className="space-y-3">
        <Skeleton className="h-4 w-40" />
        <Skeleton className="h-[4.5rem] w-full rounded-xl" />
        <Skeleton className="h-[4.5rem] w-full rounded-xl" />
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-14 w-full rounded-xl" />
        <span className="sr-only">Loading document history…</span>
      </div>
    );
  }

  if (query.isError) {
    return (
      <ErrorState
        title="Couldn't load the history"
        message={errorMessage(query.error)}
        onRetry={() => void query.refetch()}
      />
    );
  }

  const history = query.data;
  const versions = sortVersions(history.versions ?? []);
  const events = sortEvents(history.events ?? []);

  return (
    <div data-testid="history-panel" className="space-y-6">
      <section aria-labelledby="detail-history-versions">
        <h3 id="detail-history-versions" className="text-sm font-semibold leading-6 text-text">
          Extraction versions
        </h3>
        {versions.length === 0 ? (
          <p className="mt-2 text-sm leading-6 text-muted">No extraction versions recorded yet.</p>
        ) : (
          <ol className="mt-3 space-y-2.5">
            {versions.map((version) => (
              <li key={version.version} className="rounded-xl border border-border bg-surface p-3.5">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="text-sm font-semibold text-text">Version {version.version}</span>
                  {version.is_current ? <Badge tone="accent">Current</Badge> : null}
                  <span className="text-xs capitalize text-muted">{version.origin}</span>
                  {version.created_by ? (
                    <span className="text-xs text-muted">by {version.created_by}</span>
                  ) : null}
                  <span className="ml-auto text-xs tabular text-muted">
                    {fmtDateTime(version.created_at)}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs leading-5 text-muted">
                  <span>
                    {version.provider}
                    {version.model ? ` · ${version.model}` : ""}
                  </span>
                  {version.prompt_version ? <span>· Prompt {version.prompt_version}</span> : null}
                  {version.runtime_ms !== null && version.runtime_ms !== undefined ? (
                    <span>· {fmtDurationMs(version.runtime_ms)}</span>
                  ) : null}
                </div>
                {version.raw_response_digest ? (
                  <p className="mt-1 font-mono text-[0.6875rem] leading-5 text-muted">
                    Digest {version.raw_response_digest.slice(0, 12)}
                  </p>
                ) : null}
              </li>
            ))}
          </ol>
        )}
      </section>

      <section aria-labelledby="detail-history-events">
        <h3 id="detail-history-events" className="text-sm font-semibold leading-6 text-text">
          Audit events
        </h3>
        {events.length === 0 ? (
          <p className="mt-2 text-sm leading-6 text-muted">No audit events recorded yet.</p>
        ) : (
          <ol className="mt-3 border-l border-border pl-4">
            {events.map((event) => (
              <li key={event.id} className="relative pb-4 last:pb-0">
                <span
                  aria-hidden="true"
                  className="absolute -left-[21px] top-1.5 h-2 w-2 rounded-full bg-accent"
                />
                <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                  <p className="text-sm font-medium leading-6 text-text">
                    {humanizeEventType(event.event_type)}
                  </p>
                  <code className="font-mono text-[0.6875rem] text-muted">{event.event_type}</code>
                </div>
                <p className="mt-0.5 text-xs leading-5 text-muted">
                  <span>{event.actor}</span> · <span className="tabular">{fmtDateTime(event.at)}</span>
                </p>
                {hasDetail(event.detail) ? (
                  <details className="mt-1.5">
                    <summary className="inline-flex min-h-6 cursor-pointer items-center text-xs font-medium text-accent hover:underline">
                      Details
                    </summary>
                    <pre className="mt-1.5 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-raised/60 p-2.5 font-mono text-[0.6875rem] leading-5 text-text">
                      {JSON.stringify(event.detail, null, 2)}
                    </pre>
                  </details>
                ) : null}
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}

export default HistoryPanel;
