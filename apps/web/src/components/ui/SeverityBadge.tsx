import type { ReactNode } from "react";
import { AlertCircle, AlertTriangle, Info } from "lucide-react";
import { Badge, type BadgeTone } from "./Badge";
import { cn } from "./cn";

export interface SeverityBadgeProps {
  /** Validation finding severity: error | warning | info (unknown values are humanised). */
  severity: string;
  className?: string;
}

interface SeverityMeta {
  label: string;
  tone: BadgeTone;
  icon: ReactNode;
}

function humanize(value: string): string {
  const text = value.replace(/[_-]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function severityMeta(severity: string): SeverityMeta {
  switch (severity.trim().toLowerCase()) {
    case "error":
      return { label: "Error", tone: "danger", icon: <AlertCircle /> };
    case "warning":
    case "warn":
      return { label: "Warning", tone: "warning", icon: <AlertTriangle /> };
    case "info":
    case "information":
      return { label: "Info", tone: "info", icon: <Info /> };
    default:
      return { label: humanize(severity) || "Info", tone: "neutral", icon: <Info /> };
  }
}

/**
 * Finding severity: Error (blocks approval, danger), Warning (needs review,
 * amber), Info (context only, blue). Warning never borrows error red
 * (RESEARCH.md §2.4). Always label + icon + tone.
 */
export function SeverityBadge({ severity, className }: SeverityBadgeProps) {
  const meta = severityMeta(severity);
  return (
    <Badge tone={meta.tone} icon={meta.icon} className={cn(className)}>
      {meta.label}
    </Badge>
  );
}
