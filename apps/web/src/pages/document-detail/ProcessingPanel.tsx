import { AlertTriangle, Check, ExternalLink, RefreshCw, Trash2 } from "lucide-react";
import { Button, Card, Spinner, cn } from "../../components/ui";
import { PROGRESS_STEPS, progressStepIndex, stageLabel } from "../../lib/domain";

function clampPercent(value: number | null | undefined): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return 0;
  return Math.min(100, Math.max(0, Math.round(value)));
}

export interface ProcessingPanelProps {
  filename: string;
  status: string;
  stage: string;
  progress: number;
}

/**
 * Queued / processing state for a document. Shows the live progress bar, the
 * current stage label and the ordered stage stepper (RESEARCH.md §4: name the
 * stages in order, never fake a percentage).
 */
export function ProcessingPanel({ filename, status, stage, progress }: ProcessingPanelProps) {
  const percent = clampPercent(progress);
  const stepIndex = progressStepIndex(stage);
  const currentStage = stageLabel(stage || status);

  return (
    <Card data-testid="document-detail-processing" className="p-5 sm:p-6">
      <div role="status" aria-live="polite" aria-atomic="true" className="flex flex-wrap items-center gap-2.5">
        <Spinner size="sm" />
        <h2 className="text-base font-semibold tracking-[-0.01em] text-text">Processing {filename}</h2>
      </div>
      <p className="mt-1.5 max-w-2xl text-sm leading-6 text-muted">
        This page updates as each stage finishes. You can leave and come back — processing continues on the
        local service.
      </p>

      <div className="mt-5">
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span className="font-medium text-text">{currentStage}</span>
          <span className="tabular text-muted">{percent}%</span>
        </div>
        <div
          role="progressbar"
          aria-label={`Processing ${filename}`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          aria-valuetext={`${currentStage}, ${percent}%`}
          className="mt-2 h-2.5 w-full overflow-hidden rounded-full bg-raised"
        >
          <div
            className="h-full rounded-full bg-accent transition-[width] duration-300 motion-reduce:transition-none"
            style={{ width: `${percent}%` }}
          />
        </div>
      </div>

      <ol className="mt-6 grid grid-cols-1 gap-2 sm:grid-cols-5" aria-label="Processing stages">
        {PROGRESS_STEPS.map((step, index) => {
          const state = index < stepIndex ? "done" : index === stepIndex ? "current" : "pending";
          return (
            <li
              key={step.key}
              aria-current={state === "current" ? "step" : undefined}
              className={cn(
                "flex items-center gap-2 rounded-lg border px-2.5 py-2 text-xs font-medium leading-5",
                state === "done" && "border-success/30 bg-success-soft text-success-strong",
                state === "current" && "border-accent/40 bg-accent-soft text-accent-strong",
                state === "pending" && "border-border bg-surface text-muted",
              )}
            >
              <span
                aria-hidden="true"
                className={cn(
                  "inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[0.6875rem] font-semibold [&_svg]:h-3 [&_svg]:w-3",
                  state === "done" && "bg-success text-white",
                  state === "current" && "bg-accent text-accent-fg",
                  state === "pending" && "bg-raised text-muted",
                )}
              >
                {state === "done" ? <Check /> : index + 1}
              </span>
              <span>{step.label}</span>
              <span className="sr-only">
                {state === "done" ? " — completed" : state === "current" ? " — in progress" : " — not started"}
              </span>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

export interface FailedPanelProps {
  filename: string;
  errorCode: string | null;
  errorMessage: string | null;
  openOriginalUrl: string;
  onReprocess: () => void;
  onDelete: () => void;
}

/** Failed state: plain summary, error code for operators, reprocess + delete. */
export function FailedPanel({
  filename,
  errorCode,
  errorMessage,
  openOriginalUrl,
  onReprocess,
  onDelete,
}: FailedPanelProps) {
  return (
    <Card data-testid="document-detail-failed" className="p-5 sm:p-6">
      <div className="flex items-start gap-3">
        <span
          aria-hidden="true"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-danger/25 bg-danger-soft text-danger"
        >
          <AlertTriangle className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold tracking-[-0.01em] text-text">
            Couldn&apos;t process {filename}
          </h2>
          <p className="mt-1.5 max-w-2xl text-sm leading-6 text-text">
            {errorMessage?.trim() || "The local service couldn't finish processing this document."}
          </p>
          {errorCode ? (
            <p className="mt-2 text-xs leading-5 text-muted">
              Error code: <code className="font-mono text-text">{errorCode}</code>
            </p>
          ) : null}
          <p className="mt-2 text-sm leading-6 text-muted">Reprocess the document to try again.</p>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Button
              data-testid="reprocess-document"
              onClick={onReprocess}
              leftIcon={<RefreshCw />}
            >
              Reprocess document
            </Button>
            <a
              href={openOriginalUrl}
              target="_blank"
              rel="noopener noreferrer"
              data-testid="open-original"
              className="inline-flex h-9 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-control bg-surface px-3.5 text-sm font-medium leading-none tracking-[-0.005em] text-text shadow-xs transition-colors duration-150 hover:bg-raised"
            >
              <ExternalLink aria-hidden="true" className="h-4 w-4" />
              Open original file
            </a>
            <Button
              variant="danger"
              data-testid="delete-document"
              onClick={onDelete}
              leftIcon={<Trash2 />}
            >
              Delete document
            </Button>
          </div>
        </div>
      </div>
    </Card>
  );
}
