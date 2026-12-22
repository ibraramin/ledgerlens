import type { ReactNode } from "react";
import {
  BadgeCheck,
  CircleDot,
  CircleSlash,
  Clock,
  Copy,
  Eye,
  LoaderCircle,
  RefreshCw,
  Sparkles,
  XCircle,
  CircleCheckBig,
} from "lucide-react";
import { Badge, type BadgeTone } from "./Badge";
import { cn } from "./cn";

export interface StatusBadgeProps {
  /** Document / job status: queued, processing, completed, failed, … (unknown values are humanised). */
  status?: string | null;
  /** Review status: pending, in_review, approved, auto_approved (unknown values are humanised). */
  reviewStatus?: string | null;
  /** When true the review badge reads "Needs review", regardless of `reviewStatus`. */
  needsReview?: boolean;
  /** Adds the "Possible duplicate" warning badge. */
  isNearDuplicate?: boolean;
  className?: string;
}

interface BadgeMeta {
  key: string;
  label: string;
  tone: BadgeTone;
  icon: ReactNode;
  title?: string;
}

function normalize(value: string): string {
  return value.trim().toLowerCase().replace(/[\s-]+/g, "_");
}

function humanize(value: string): string {
  const text = value.replace(/[_-]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function statusMeta(raw: string): BadgeMeta {
  const key = normalize(raw);
  switch (key) {
    case "queued":
      return { key: "status", label: "Queued", tone: "neutral", icon: <Clock /> };
    case "processing":
    case "running":
    case "started":
      return {
        key: "status",
        label: "Processing",
        tone: "info",
        icon: <LoaderCircle className="motion-safe:animate-spin" />,
      };
    case "completed":
      return { key: "status", label: "Completed", tone: "success", icon: <CircleCheckBig /> };
    case "succeeded":
    case "success":
      return { key: "status", label: "Succeeded", tone: "success", icon: <CircleCheckBig /> };
    case "failed":
      return { key: "status", label: "Failed", tone: "danger", icon: <XCircle /> };
    case "retrying":
      return { key: "status", label: "Retrying", tone: "info", icon: <RefreshCw /> };
    case "cancelled":
    case "canceled":
      return { key: "status", label: "Cancelled", tone: "neutral", icon: <CircleSlash /> };
    default:
      return { key: "status", label: humanize(raw), tone: "neutral", icon: <CircleDot /> };
  }
}

function reviewMeta(raw: string): BadgeMeta {
  const key = normalize(raw);
  switch (key) {
    case "pending":
    case "needs_review":
    case "needsreview":
      return { key: "review", label: "Needs review", tone: "warning", icon: <Eye /> };
    case "in_review":
      return { key: "review", label: "In review", tone: "info", icon: <CircleDot /> };
    case "approved":
      return { key: "review", label: "Approved", tone: "success", icon: <BadgeCheck /> };
    case "auto_approved":
    case "autoapproved":
      return { key: "review", label: "Auto-approved", tone: "success", icon: <Sparkles /> };
    default:
      return { key: "review", label: humanize(raw), tone: "neutral", icon: <CircleDot /> };
  }
}

/**
 * One vocabulary for document + review state across tables, detail, filters:
 * Completed / Failed / Needs review / Approved / Auto-approved / Possible duplicate
 * (RESEARCH.md §2.1, §2.4). Each badge carries a word + icon + tone.
 */
export function StatusBadge({
  status,
  reviewStatus,
  needsReview = false,
  isNearDuplicate = false,
  className,
}: StatusBadgeProps) {
  const badges: BadgeMeta[] = [];

  if (status) badges.push(statusMeta(status));

  // Review state only applies once processing finished: a queued/processing or
  // failed document is not "Needs review" (failed items are reprocessed, not approved).
  const statusKey = status ? normalize(status) : "";
  if (!statusKey || statusKey === "completed") {
    if (needsReview) {
      badges.push({ key: "review", label: "Needs review", tone: "warning", icon: <Eye /> });
    } else if (reviewStatus) {
      badges.push(reviewMeta(reviewStatus));
    }
  }

  if (isNearDuplicate) {
    badges.push({
      key: "duplicate",
      label: "Possible duplicate",
      tone: "warning",
      icon: <Copy />,
      title: "Possible duplicate — check the matched fields before approving.",
    });
  }

  if (badges.length === 0) return null;

  return (
    <span className={cn("inline-flex flex-wrap items-center gap-1.5", className)}>
      {badges.map((badge) => (
        <Badge key={badge.key} tone={badge.tone} icon={badge.icon} title={badge.title}>
          {badge.label}
        </Badge>
      ))}
    </span>
  );
}
