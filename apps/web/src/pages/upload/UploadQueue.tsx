import { Link } from "react-router-dom";
import { ArrowRight, Check, Circle, FileText, RefreshCw } from "lucide-react";
import { Button, Card, CardContent, CardHeader, StatusBadge, cn } from "../../components/ui";
import {
  PROGRESS_STEPS,
  progressStepIndex,
  stageLabel,
} from "../../lib/domain";
import {
  clampProgress,
  failureHint,
  isTerminalStatus,
  type TrackedDocument,
} from "./helpers";

export interface UploadQueueProps {
  items: readonly TrackedDocument[];
  reprocessingIds: ReadonlySet<string>;
  onReprocess: (id: string) => void;
  onClearFinished: () => void;
}

type StepState = "done" | "current" | "pending";

function stepPosition(item: TrackedDocument): number {
  if (item.status === "completed") return PROGRESS_STEPS.length;
  const raw = progressStepIndex(item.stage);
  if (raw >= 0) return raw;
  if (item.status === "queued") return 0;
  return -1;
}

function stepStateLabel(state: StepState): string {
  if (state === "done") return "done";
  if (state === "current") return "current step";
  return "not started";
}

function ProgressStepper({ item }: { item: TrackedDocument }) {
  const position = stepPosition(item);
  return (
    <ol
      aria-label={`Processing steps for ${item.filename}`}
      className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs"
    >
      {PROGRESS_STEPS.map((step, index) => {
        const state: StepState =
          index < position ? "done" : index === position ? "current" : "pending";
        return (
          <li
            key={step.key}
            aria-current={state === "current" ? "step" : undefined}
            className={cn(
              "inline-flex items-center gap-1",
              state === "done" && "text-muted",
              state === "current" && "font-medium text-text",
              state === "pending" && "text-muted opacity-70",
            )}
          >
            {state === "done" ? (
              <Check aria-hidden="true" className="h-3 w-3 shrink-0 text-success" />
            ) : state === "current" ? (
              <span aria-hidden="true" className="h-2 w-2 shrink-0 rounded-full bg-accent" />
            ) : (
              <Circle aria-hidden="true" className="h-3 w-3 shrink-0" />
            )}
            <span>
              {step.label}
              <span className="sr-only"> ({stepStateLabel(state)})</span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function QueueItem({
  item,
  reprocessing,
  onReprocess,
}: {
  item: TrackedDocument;
  reprocessing: boolean;
  onReprocess: (id: string) => void;
}) {
  const progress = clampProgress(item.progress);
  const stageText = stageLabel(item.stage || item.status);
  const position = stepPosition(item);
  const stepText =
    item.status === "failed"
      ? null
      : item.status === "completed"
        ? "All steps done"
        : position >= 0 && position < PROGRESS_STEPS.length
          ? `Step ${position + 1} of ${PROGRESS_STEPS.length}`
          : null;
  const barTone =
    item.status === "failed"
      ? "bg-danger"
      : item.status === "completed"
        ? "bg-success"
        : "bg-accent";

  return (
    <li
      data-testid="upload-item"
      data-document-id={item.id}
      data-status={item.status}
      className="px-5 py-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-1 items-start gap-2">
          <FileText aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-muted" />
          <div className="min-w-0">
            <p className="truncate text-sm font-medium text-text" title={item.filename}>
              {item.filename}
            </p>
          </div>
        </div>
        <StatusBadge status={item.status} />
      </div>

      <div className="mt-3">
        <div
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={progress}
          aria-label={`Processing ${item.filename}: ${stageText}`}
          className="h-2 w-full overflow-hidden rounded-full bg-raised"
        >
          <div
            className={cn("h-full rounded-full transition-[width] duration-300", barTone)}
            style={{ width: `${progress}%` }}
          />
        </div>
        <p className="mt-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 text-xs text-muted">
          <span>
            Stage: {stageText}
            {stepText ? ` · ${stepText}` : null}
          </span>
          <span className="tabular">{progress}%</span>
        </p>
      </div>

      {item.status === "failed" ? (
        <div className="mt-3 space-y-2">
          <div className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs leading-5 text-danger-strong">
            {item.error_code ? (
              <p className="font-mono text-[0.6875rem] font-semibold">{item.error_code}</p>
            ) : null}
            <p>{failureHint(item.error_code)}</p>
          </div>
          <Button
            variant="secondary"
            size="sm"
            data-testid="upload-reprocess"
            loading={reprocessing}
            loadingLabel="Reprocessing…"
            leftIcon={<RefreshCw />}
            onClick={() => onReprocess(item.id)}
          >
            Reprocess document
          </Button>
        </div>
      ) : (
        <>
          <ProgressStepper item={item} />
          {item.status === "completed" ? (
            <div className="mt-3">
              <Link
                to={`/documents/${item.id}`}
                className="inline-flex min-h-6 items-center gap-1 text-sm font-medium text-accent underline-offset-4 hover:underline"
              >
                View document
                <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
              </Link>
            </div>
          ) : null}
        </>
      )}
    </li>
  );
}

/**
 * Live list of documents uploaded this session. Each row announces its status
 * in text + icon (never colour alone) and exposes a progressbar for AT.
 */
export function UploadQueue({
  items,
  reprocessingIds,
  onReprocess,
  onClearFinished,
}: UploadQueueProps) {
  const finishedCount = items.filter((item) => isTerminalStatus(item.status)).length;
  return (
    <Card data-testid="upload-queue">
      <CardHeader
        title="Processing queue"
        description="Documents you uploaded this session and where each one is up to."
        actions={
          finishedCount > 0 ? (
            <Button variant="ghost" size="sm" onClick={onClearFinished}>
              Clear finished
            </Button>
          ) : undefined
        }
      />
      {items.length === 0 ? (
        <CardContent>
          <p className="text-sm text-muted">
            No documents are being processed yet. Files you upload appear here while they are
            read and checked.
          </p>
        </CardContent>
      ) : (
        <CardContent className="p-0">
          <ul className="divide-y divide-border">
            {items.map((item) => (
              <QueueItem
                key={item.id}
                item={item}
                reprocessing={reprocessingIds.has(item.id)}
                onReprocess={onReprocess}
              />
            ))}
          </ul>
        </CardContent>
      )}
    </Card>
  );
}
