/**
 * Locale-aware formatting helpers for LedgerLens UI copy (RESEARCH.md §2.2).
 * Raw values stay numeric; format only at render time.
 */

const DASH = "—";

const MONTHS_SHORT = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

const DATE_ONLY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

function isNil(value: number | null | undefined): value is null | undefined {
  return value === null || value === undefined || Number.isNaN(value);
}

export interface MoneyOptions {
  /** Append the ISO 4217 currency code (default true). */
  showCode?: boolean;
  /** Use the locale currency symbol instead of the code (ignored when no code). */
  symbol?: boolean;
  minimumFractionDigits?: number;
  maximumFractionDigits?: number;
  locale?: string;
}

/**
 * Format a monetary amount. Default output attaches the ISO 4217 code so a bare
 * symbol is never ambiguous: `1,234.50 USD`. Missing values render as an em dash.
 */
export function fmtMoney(
  value: number | null | undefined,
  currency?: string | null,
  opts: MoneyOptions = {},
): string {
  if (isNil(value)) return DASH;
  const {
    showCode = true,
    symbol = false,
    minimumFractionDigits = 2,
    maximumFractionDigits = 2,
    locale,
  } = opts;
  const code = (currency ?? "").trim().toUpperCase();
  const digits = { minimumFractionDigits, maximumFractionDigits };
  const plain = () => new Intl.NumberFormat(locale, digits).format(value);
  if (!code) return plain();
  if (symbol && !showCode) {
    try {
      return new Intl.NumberFormat(locale, {
        style: "currency",
        currency: code,
        ...digits,
      }).format(value);
    } catch {
      return `${plain()} ${code}`;
    }
  }
  return `${plain()} ${code}`;
}

export function fmtNumber(
  value: number | null | undefined,
  decimals?: number,
  locale?: string,
): string {
  if (isNil(value)) return DASH;
  if (decimals === undefined) {
    return new Intl.NumberFormat(locale, { maximumFractionDigits: 3 }).format(value);
  }
  return new Intl.NumberFormat(locale, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
}

export function fmtCompactNumber(
  value: number | null | undefined,
  locale = "en-US",
): string {
  if (isNil(value)) return DASH;
  try {
    return new Intl.NumberFormat(locale, {
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(value);
  } catch {
    return fmtNumber(value);
  }
}

interface DateParts {
  year: number;
  month: number; // 1-12
  day: number;
  hours: number;
  minutes: number;
}

/** Parse an ISO date/datetime without timezone-shifting date-only strings. */
function parseDateParts(iso: string): DateParts | null {
  const trimmed = iso.trim();
  if (!trimmed) return null;
  const dateOnly = DATE_ONLY_RE.exec(trimmed);
  if (dateOnly) {
    return {
      year: Number(dateOnly[1]),
      month: Number(dateOnly[2]),
      day: Number(dateOnly[3]),
      hours: 0,
      minutes: 0,
    };
  }
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) return null;
  return {
    year: parsed.getFullYear(),
    month: parsed.getMonth() + 1,
    day: parsed.getDate(),
    hours: parsed.getHours(),
    minutes: parsed.getMinutes(),
  };
}

/** `2026-03-27` -> `27 Mar 2026`; null/invalid -> em dash. */
export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const parts = parseDateParts(iso);
  if (!parts) return iso;
  const month = MONTHS_SHORT[parts.month - 1] ?? String(parts.month);
  return `${parts.day} ${month} ${parts.year}`;
}

/** Longer detail form: `27 March 2026`. */
export function fmtDateLong(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const parts = parseDateParts(iso);
  if (!parts) return iso;
  const month = new Intl.DateTimeFormat("en-GB", { month: "long" }).format(
    new Date(2000, parts.month - 1, 1),
  );
  return `${parts.day} ${month} ${parts.year}`;
}

/** `27 Mar 2026, 14:05` in local time (null -> em dash). */
export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const parts = parseDateParts(iso);
  if (!parts) return iso;
  const month = MONTHS_SHORT[parts.month - 1] ?? String(parts.month);
  return `${parts.day} ${month} ${parts.year}, ${pad2(parts.hours)}:${pad2(parts.minutes)}`;
}

/** ISO date (YYYY-MM-DD) for `<input type="date">` and API filters. */
export function formatIsoDate(value: string | Date | null | undefined): string {
  if (!value) return "";
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (!trimmed) return "";
    const dateOnly = DATE_ONLY_RE.exec(trimmed);
    if (dateOnly) return trimmed;
    const parts = parseDateParts(trimmed);
    if (!parts) return "";
    return `${parts.year}-${pad2(parts.month)}-${pad2(parts.day)}`;
  }
  if (Number.isNaN(value.getTime())) return "";
  return `${value.getFullYear()}-${pad2(value.getMonth() + 1)}-${pad2(value.getDate())}`;
}

/** Humanised relative time: `just now`, `5 min ago`, `3 h ago`, `2 d ago`. */
export function fmtTimeAgo(
  iso: string | null | undefined,
  now: number = Date.now(),
): string {
  if (!iso) return DASH;
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  const diffSec = Math.max(0, Math.round((now - parsed.getTime()) / 1000));
  if (diffSec < 45) return "just now";
  const minutes = Math.round(diffSec / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days} d ago`;
  return fmtDate(iso);
}

/** 1536 -> `1.5 KB`; 0 -> `0 B`. */
export function fmtBytes(bytes: number | null | undefined): string {
  if (isNil(bytes) || bytes < 0) return DASH;
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB", "TB"] as const;
  let value = bytes / 1024;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  const digits = value >= 10 ? 0 : 1;
  return `${value.toFixed(digits)} ${units[unitIndex]}`;
}

/** 0.92 -> `92%`; null -> em dash. Expects a 0..1 fraction. */
export function fmtPercent(
  fraction: number | null | undefined,
  digits = 0,
): string {
  if (isNil(fraction)) return DASH;
  return `${(fraction * 100).toFixed(digits)}%`;
}

/** 212 -> `212 ms`; 1234 -> `1.2 s`; 65000 -> `1m 05s`. */
export function fmtDurationMs(ms: number | null | undefined): string {
  if (isNil(ms) || ms < 0) return DASH;
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  const totalSeconds = Math.round(ms / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}m ${pad2(seconds)}s`;
}

/** `1 invoice` / `2 invoices`. */
export function pluralize(
  count: number,
  singular: string,
  plural?: string,
): string {
  const word = count === 1 ? singular : (plural ?? `${singular}s`);
  return `${fmtNumber(count)} ${word}`;
}

export interface HighlightSegment {
  text: string;
  match: boolean;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Split text into matched/unmatched segments for search-snippet highlighting.
 * Pure helper: the UI maps segments to `<mark>` nodes.
 */
export function splitHighlight(text: string, terms: string[]): HighlightSegment[] {
  if (!text) return [];
  const cleaned = terms
    .map((term) => term.trim())
    .filter((term) => term.length > 0)
    .sort((a, b) => b.length - a.length);
  if (cleaned.length === 0) return [{ text, match: false }];
  const pattern = new RegExp(`(${cleaned.map(escapeRegExp).join("|")})`, "gi");
  const segments: HighlightSegment[] = [];
  let lastIndex = 0;
  for (const found of text.matchAll(pattern)) {
    const index = found.index ?? 0;
    if (index > lastIndex) {
      segments.push({ text: text.slice(lastIndex, index), match: false });
    }
    segments.push({ text: found[0], match: true });
    lastIndex = index + found[0].length;
  }
  if (lastIndex < text.length) {
    segments.push({ text: text.slice(lastIndex), match: false });
  }
  return segments.length > 0 ? segments : [{ text, match: false }];
}
