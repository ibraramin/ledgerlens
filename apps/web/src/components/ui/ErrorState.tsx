import { AlertTriangle, RefreshCw } from "lucide-react";
import { Button } from "./Button";
import { cn } from "./cn";

export interface ErrorStateProps {
  /** Plain-language heading. Defaults to "Something went wrong". */
  title?: string;
  /** What failed and what is still safe — no error codes or "An error occurred". */
  message: string;
  onRetry?: () => void;
  /** Defaults to "Try again". */
  retryLabel?: string;
  className?: string;
}

/** Inline fallback for failed loads. Keep copy human and keep the user's context. */
export function ErrorState({
  title = "Something went wrong",
  message,
  onRetry,
  retryLabel = "Try again",
  className,
}: ErrorStateProps) {
  return (
    <div role="alert" className={cn("flex flex-col items-center justify-center px-6 py-10 text-center", className)}>
      <div
        aria-hidden="true"
        className="mb-4 flex h-12 w-12 items-center justify-center rounded-full border border-danger/25 bg-danger-soft text-danger"
      >
        <AlertTriangle className="h-5 w-5" />
      </div>
      <h3 className="text-base font-semibold tracking-[-0.01em] text-text">{title}</h3>
      <p className="mt-1.5 max-w-md text-sm leading-6 text-muted">{message}</p>
      {onRetry ? (
        <div className="mt-5">
          <Button variant="secondary" leftIcon={<RefreshCw />} onClick={onRetry}>
            {retryLabel}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
