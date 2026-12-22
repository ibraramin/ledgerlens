import { LoaderCircle } from "lucide-react";
import { cn } from "./cn";

export type SpinnerSize = "sm" | "md" | "lg";

export interface SpinnerProps {
  /** Optional visible label. With a label the spinner announces itself via role="status". */
  label?: string;
  size?: SpinnerSize;
  className?: string;
}

const SIZE_CLASSES: Record<SpinnerSize, string> = {
  sm: "h-4 w-4",
  md: "h-5 w-5",
  lg: "h-7 w-7",
};

/**
 * Loading indicator. Inside a button (which already carries aria-busy and a
 * label) render it without `label` so it stays hidden from assistive tech.
 */
export function Spinner({ label, size = "md", className }: SpinnerProps) {
  const icon = (
    <LoaderCircle
      aria-hidden="true"
      className={cn("animate-spin motion-reduce:animate-none", SIZE_CLASSES[size], label ? undefined : className)}
    />
  );

  if (!label) return icon;

  return (
    <span role="status" className={cn("inline-flex items-center gap-2 text-sm text-muted", className)}>
      {icon}
      <span>{label}</span>
    </span>
  );
}
