import { useId } from "react";
import { cn } from "./cn";

export interface BrandMarkProps {
  className?: string;
  /** Provide only when the mark stands alone (no adjacent wordmark). */
  title?: string;
}

/**
 * LedgerLens mark: a ledger's ruled lines read through a lens.
 * Pure inline SVG — no external asset. When next to the wordmark it is
 * decorative (aria-hidden).
 */
export function BrandMark({ className, title }: BrandMarkProps) {
  const gradientId = `ll-mark-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;

  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      className={cn("h-8 w-8 shrink-0", className)}
      role={title ? "img" : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
      focusable="false"
    >
      <defs>
        <linearGradient id={gradientId} x1="4" y1="2" x2="28" y2="30" gradientUnits="userSpaceOnUse">
          <stop stopColor="#818cf8" />
          <stop offset="1" stopColor="#4f46e5" />
        </linearGradient>
      </defs>
      <rect x="1" y="1" width="30" height="30" rx="8" fill={`url(#${gradientId})`} />
      <rect x="1" y="1" width="30" height="30" rx="8" stroke="rgb(255 255 255 / 0.18)" strokeWidth="1" />
      <path
        d="M8 11.2h8.2M8 16h5.6M8 20.8h8.2"
        stroke="#ffffff"
        strokeWidth="2.1"
        strokeLinecap="round"
      />
      <circle cx="20.2" cy="15.2" r="4.6" stroke="#ffffff" strokeWidth="2.1" />
      <path d="M23.6 18.6 26.4 21.4" stroke="#ffffff" strokeWidth="2.1" strokeLinecap="round" />
    </svg>
  );
}
