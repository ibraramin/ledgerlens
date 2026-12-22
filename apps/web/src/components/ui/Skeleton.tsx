import { cn } from "./cn";

export interface SkeletonProps {
  className?: string;
}

/** Pulsing placeholder block. Hides itself from assistive tech; wrap in a status region or pair with text. */
export function Skeleton({ className }: SkeletonProps) {
  return (
    <div
      aria-hidden="true"
      className={cn("animate-pulse rounded-md bg-skeleton motion-reduce:animate-none", className)}
    />
  );
}

export interface SkeletonTextProps {
  /** Number of lines; the last line is shortened. */
  lines?: number;
  className?: string;
}

export function SkeletonText({ lines = 3, className }: SkeletonTextProps) {
  const count = Math.max(1, Math.floor(lines));
  return (
    <div aria-hidden="true" className={cn("space-y-2", className)}>
      {Array.from({ length: count }, (_, index) => (
        <Skeleton
          key={index}
          className={cn("h-3.5 rounded", index === count - 1 && count > 1 ? "w-3/5" : "w-full")}
        />
      ))}
    </div>
  );
}

export interface SkeletonTableProps {
  rows?: number;
  /** Number of placeholder columns (a leading checkbox column is added when `checkbox` is true). */
  cols?: number;
  checkbox?: boolean;
  className?: string;
  /** Announced to assistive tech while loading. */
  label?: string;
}

/**
 * Skeleton rows for an initial table load — keeps the table frame stable
 * (header band + rows) instead of showing a full-page spinner (RESEARCH.md §4).
 */
export function SkeletonTable({
  rows = 6,
  cols = 5,
  checkbox = false,
  className,
  label = "Loading table",
}: SkeletonTableProps) {
  const columnCount = Math.max(1, Math.floor(cols));
  const rowCount = Math.max(1, Math.floor(rows));

  const widthFor = (col: number): string => {
    if (col === 0) return "w-40";
    if (col === 1) return "w-24";
    if (col === columnCount - 1) return "ml-auto w-16";
    return "w-20";
  };

  return (
    <div
      role="status"
      aria-live="polite"
      className={cn("overflow-hidden rounded-xl border border-border bg-surface", className)}
    >
      {/* Header band keeps the eye anchored while rows load. */}
      <div aria-hidden="true" className="flex items-center gap-4 border-b border-border bg-raised/70 px-4 py-3">
        {checkbox ? <Skeleton className="h-4 w-4 rounded" /> : null}
        {Array.from({ length: columnCount }, (_, col) => (
          <Skeleton key={col} className={cn("h-2.5 rounded", widthFor(col))} />
        ))}
      </div>
      <div aria-hidden="true">
        {Array.from({ length: rowCount }, (_, row) => (
          <div
            key={row}
            className="flex items-center gap-4 border-b border-border px-4 py-3.5 last:border-b-0"
          >
            {checkbox ? <Skeleton className="h-4 w-4 rounded" /> : null}
            {Array.from({ length: columnCount }, (_, col) => (
              <Skeleton key={col} className={cn("h-3.5 rounded", widthFor(col))} />
            ))}
          </div>
        ))}
      </div>
      <span className="sr-only">{label}…</span>
    </div>
  );
}
