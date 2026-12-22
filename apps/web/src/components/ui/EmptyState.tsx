import type { ReactNode } from "react";
import { Inbox } from "lucide-react";
import { cn } from "./cn";

export interface EmptyStateProps {
  /** Decorative icon (defaults to an inbox). */
  icon?: ReactNode;
  /** Why it's empty — e.g. "No documents yet". */
  title: string;
  /** One line of context. */
  description?: ReactNode;
  /** One primary action — e.g. an "Upload invoice" button. */
  action?: ReactNode;
  className?: string;
}

/**
 * Empty state = why it's empty + one primary action (RESEARCH.md §4).
 * Never "No data": say what is missing and what to do next.
 */
export function EmptyState({ icon, title, description, action, className }: EmptyStateProps) {
  return (
    <div className={cn("flex flex-col items-center justify-center px-6 py-12 text-center", className)}>
      <div
        aria-hidden="true"
        className="mb-4 flex h-12 w-12 items-center justify-center rounded-full border border-border bg-raised text-muted [&_svg]:size-5"
      >
        {icon ?? <Inbox />}
      </div>
      <h3 className="text-base font-semibold tracking-[-0.01em] text-text">{title}</h3>
      {description ? <p className="mt-1.5 max-w-sm text-sm leading-6 text-muted">{description}</p> : null}
      {action ? <div className="mt-5 flex flex-wrap items-center justify-center gap-2">{action}</div> : null}
    </div>
  );
}
