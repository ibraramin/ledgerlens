/**
 * Lightweight fixed-row-height windowing for the Documents table (Plan 5).
 * Pure math so it can be unit tested without a DOM: the page renders
 * `rows.slice(start, end)` between two spacer rows sized by paddingTop /
 * paddingBottom inside a scrollable container.
 */

/** Only window when a page has more rows than this; smaller pages render plainly. */
export const VIRTUALIZE_AFTER = 30;

/** Row height (px) used by the virtualized table; matches the `h-14` row class. */
export const VIRTUAL_ROW_HEIGHT = 56;

/** Extra rows rendered above and below the viewport to hide scroll seams. */
export const DEFAULT_OVERSCAN = 3;

export interface VirtualWindowInput {
  /** Total number of rows in the current page. */
  count: number;
  /** Fixed row height in px (must be > 0; falls back to 1 otherwise). */
  rowHeight: number;
  /** Height of the scroll viewport in px. */
  viewportHeight: number;
  /** Current scrollTop of the scroll container in px. */
  scrollTop: number;
  /** Extra rows rendered outside the viewport (default 3). */
  overscan?: number;
}

export interface VirtualWindow {
  /** First row index to render (inclusive). */
  start: number;
  /** Row index after the last rendered row (exclusive). */
  end: number;
  /** Spacer height above the rendered rows, in px. */
  paddingTop: number;
  /** Spacer height below the rendered rows, in px. */
  paddingBottom: number;
  /** Full content height (`count * rowHeight`), in px. */
  totalHeight: number;
  /** Number of rows that fit in the viewport (at least 1 when count > 0). */
  visibleCount: number;
}

function clampInt(value: number, min: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.max(min, Math.floor(value));
}

/**
 * Compute the visible slice of a fixed-height list. Tolerates zero/empty counts,
 * zero viewport height and out-of-range scroll positions (clamps to the ends).
 */
export function computeVirtualWindow({
  count,
  rowHeight,
  viewportHeight,
  scrollTop,
  overscan = DEFAULT_OVERSCAN,
}: VirtualWindowInput): VirtualWindow {
  const total = clampInt(count, 0);
  const height = Number.isFinite(rowHeight) && rowHeight > 0 ? rowHeight : 1;
  const viewport = Number.isFinite(viewportHeight) ? Math.max(0, viewportHeight) : 0;
  const scroll = Number.isFinite(scrollTop) ? Math.max(0, scrollTop) : 0;
  const buffer = clampInt(overscan, 0);

  if (total === 0) {
    return { start: 0, end: 0, paddingTop: 0, paddingBottom: 0, totalHeight: 0, visibleCount: 0 };
  }

  const visibleCount = Math.max(1, Math.ceil(viewport / height));
  const firstVisible = Math.floor(scroll / height);
  const start = Math.max(0, Math.min(total - 1, firstVisible - buffer));
  const end = Math.max(start, Math.min(total, firstVisible + visibleCount + buffer));

  return {
    start,
    end,
    paddingTop: start * height,
    paddingBottom: (total - end) * height,
    totalHeight: total * height,
    visibleCount,
  };
}
