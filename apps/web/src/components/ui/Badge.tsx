import type { ReactNode } from "react";
import { cn } from "./cn";

export type BadgeTone = "neutral" | "success" | "warning" | "danger" | "info" | "accent";

export interface BadgeProps {
  tone?: BadgeTone;
  /** Decorative icon (use aria-hidden icons — the text always carries the meaning). */
  icon?: ReactNode;
  children: ReactNode;
  className?: string;
  title?: string;
}

const TONES: Record<BadgeTone, string> = {
  neutral: "border-border bg-raised text-text",
  success: "border-success/30 bg-success-soft text-success-strong",
  warning: "border-warning/35 bg-warning-soft text-warning-strong",
  danger: "border-danger/30 bg-danger-soft text-danger-strong",
  info: "border-info/30 bg-info-soft text-info-strong",
  accent: "border-accent/25 bg-accent-soft text-accent-strong",
};

/**
 * Status pill. Always label + tone + icon — never colour alone
 * (RESEARCH.md §2.4, WCAG 1.4.1). Keep labels to 1–2 words, sentence case.
 */
export function Badge({ tone = "neutral", icon, children, className, title }: BadgeProps) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium leading-5 [&_svg]:size-3.5 [&_svg]:shrink-0",
        TONES[tone],
        className,
      )}
    >
      {icon ? (
        <span aria-hidden="true" className="inline-flex shrink-0 items-center">
          {icon}
        </span>
      ) : null}
      {children}
    </span>
  );
}
