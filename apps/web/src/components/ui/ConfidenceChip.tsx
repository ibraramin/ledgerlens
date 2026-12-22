import { AlertTriangle, CheckCircle2, MinusCircle } from "lucide-react";
import { confidenceBand, type ConfidenceLevel } from "../../lib/domain";
import { cn } from "./cn";

/** Plain-words explanation shown on hover (title) and referenced in docs/tooltips. */
export const CONFIDENCE_EXPLANATION =
  "Confidence estimates how likely the extracted value is correct; it does not prove it.";

export interface ConfidenceChipProps {
  /** Raw 0..1 confidence score. null / undefined renders "No confidence". */
  score: number | null | undefined;
  /** Review threshold (0..1). Defaults to the domain default (0.8). */
  threshold?: number;
  /** Show the word band: "92% · High confidence" (default). False shows "92%" with the band kept for screen readers. */
  showWord?: boolean;
  className?: string;
}

const TONES: Record<ConfidenceLevel, string> = {
  high: "border-success/25 bg-success-soft text-success-strong",
  review: "border-warning/35 bg-warning-soft text-warning-strong",
  none: "border-border bg-raised text-muted",
};

/**
 * Confidence bucket + whole percent (RESEARCH.md §2.3): "92% · High confidence".
 * Icon + word + tone — never colour alone. Visually distinct from SeverityBadge:
 * compact rounded-md chip with a check / warning / dash icon per band.
 */
export function ConfidenceChip({ score, threshold, showWord = true, className }: ConfidenceChipProps) {
  const band = confidenceBand(score, threshold);
  const Icon = band.level === "high" ? CheckCircle2 : band.level === "review" ? AlertTriangle : MinusCircle;
  const hasPercent = band.percent !== null;

  return (
    <span
      title={CONFIDENCE_EXPLANATION}
      className={cn(
        "tabular inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border px-2 py-0.5 text-xs font-medium leading-5",
        TONES[band.level],
        className,
      )}
    >
      <Icon aria-hidden="true" strokeWidth={2.25} className="h-3.5 w-3.5 shrink-0" />
      <span>
        {hasPercent ? (showWord ? `${band.percent}% · ${band.label}` : `${band.percent}%`) : band.label}
        {hasPercent && !showWord ? <span className="sr-only"> · {band.label}</span> : null}
      </span>
    </span>
  );
}
