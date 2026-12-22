import { Component, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle, RotateCw } from "lucide-react";

export interface ErrorBoundaryProps {
  children: ReactNode;
  /** Optional replacement UI; defaults to the built-in friendly fallback. */
  fallback?: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

/**
 * Catches render errors anywhere below it and shows a plain-language fallback
 * with a single recovery action. The technical message is shown as secondary
 * detail so reviewers can report it; the full error is logged to the console.
 */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, message: "" };

  static getDerivedStateFromError(error: unknown): ErrorBoundaryState {
    return {
      hasError: true,
      message: error instanceof Error && error.message ? error.message : "This screen couldn't be displayed.",
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("LedgerLens UI error:", error, info.componentStack);
  }

  private handleReload = (): void => {
    window.location.reload();
  };

  render(): ReactNode {
    if (!this.state.hasError) return this.props.children;
    if (this.props.fallback) return this.props.fallback;

    return (
      <div className="flex min-h-dvh items-center justify-center bg-bg px-4 py-12">
        <div
          role="alert"
          className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 text-center shadow-card sm:p-8"
        >
          <div
            aria-hidden="true"
            className="mx-auto mb-5 flex h-12 w-12 items-center justify-center rounded-full border border-danger/25 bg-danger-soft text-danger"
          >
            <AlertTriangle className="h-5 w-5" />
          </div>
          <h1 className="text-xl font-semibold tracking-[-0.015em] text-text">Something went wrong</h1>
          <p className="mt-2 text-sm leading-6 text-muted">
            This screen couldn't be displayed. Your documents and edits are safe — nothing has left this machine.
          </p>
          {this.state.message ? (
            <p className="mt-3 break-words rounded-lg border border-border bg-raised px-3 py-2 text-left font-mono text-xs leading-5 text-muted">
              {this.state.message}
            </p>
          ) : null}
          <button
            type="button"
            onClick={this.handleReload}
            className="mt-6 inline-flex h-9 items-center justify-center gap-2 rounded-lg bg-accent px-4 text-sm font-medium text-accent-fg shadow-xs transition-colors hover:bg-accent-hover [&_svg]:h-4 [&_svg]:w-4"
          >
            <RotateCw aria-hidden="true" />
            Reload page
          </button>
        </div>
      </div>
    );
  }
}
