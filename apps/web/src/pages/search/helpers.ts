import type { SearchMode, SearchParams, SearchScoreBreakdown } from "../../types";
import {
  DOCUMENT_STATUS_LABELS,
  DOC_TYPE_LABELS,
  RULE_LABELS,
  docTypeLabel,
  documentStatusLabel,
  ruleLabel,
} from "../../lib/domain";
import { fmtDate, fmtDurationMs, fmtNumber } from "../../lib/format";

export type YesNoFilter = "" | "yes" | "no";

export interface SearchFilterState {
  doc_type: string;
  status: string;
  needs_review: YesNoFilter;
  supplier: string;
  currency: string;
  has_findings: YesNoFilter;
  validation_rule: string;
  invoice_date_from: string;
  invoice_date_to: string;
  total_min: string;
  total_max: string;
  batch_id: string;
  created_from: string;
  created_to: string;
}

export interface SearchUrlState {
  q: string;
  mode: SearchMode;
  rerank: boolean;
  filters: SearchFilterState;
}

export const DEFAULT_SEARCH_MODE: SearchMode = "hybrid";

export const EMPTY_SEARCH_FILTERS: SearchFilterState = {
  doc_type: "",
  status: "",
  needs_review: "",
  supplier: "",
  currency: "",
  has_findings: "",
  validation_rule: "",
  invoice_date_from: "",
  invoice_date_to: "",
  total_min: "",
  total_max: "",
  batch_id: "",
  created_from: "",
  created_to: "",
};

/** Stable order for URL params, chips and tests. */
export const SEARCH_FILTER_KEYS: readonly (keyof SearchFilterState)[] = [
  "doc_type",
  "status",
  "needs_review",
  "supplier",
  "currency",
  "has_findings",
  "validation_rule",
  "invoice_date_from",
  "invoice_date_to",
  "total_min",
  "total_max",
  "batch_id",
  "created_from",
  "created_to",
];

export const SEARCH_MODES: readonly SearchMode[] = ["keyword", "semantic", "hybrid"];

export interface SearchModeOption {
  value: SearchMode;
  label: string;
  hint: string;
  testId: string;
}

export const SEARCH_MODE_OPTIONS: readonly SearchModeOption[] = [
  {
    value: "keyword",
    label: "Keyword",
    hint: "Exact terms and BM25 ranking.",
    testId: "search-mode-keyword",
  },
  {
    value: "semantic",
    label: "Semantic",
    hint: "Finds related meaning.",
    testId: "search-mode-semantic",
  },
  {
    value: "hybrid",
    label: "Hybrid",
    hint: "Combines both signals (recommended).",
    testId: "search-mode-hybrid",
  },
];

export const EXAMPLE_QUERIES: readonly string[] = [
  "invoice",
  "office supplies",
  "total mismatch",
];

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Loose UUID-shape check (8-4-4-4-12 hex) so the client never fires an invalid batch request. */
export function isUuid(value: string | null | undefined): boolean {
  if (!value) return false;
  return UUID_RE.test(value.trim());
}

function parseBoolParam(value: string | null): boolean | null {
  if (value === null) return null;
  const normalized = value.trim().toLowerCase();
  if (normalized === "1" || normalized === "true" || normalized === "yes" || normalized === "on") {
    return true;
  }
  if (normalized === "0" || normalized === "false" || normalized === "no" || normalized === "off") {
    return false;
  }
  return null;
}

function readYesNo(value: string | null): YesNoFilter {
  const parsed = parseBoolParam(value);
  if (parsed === null) return "";
  return parsed ? "yes" : "no";
}

function readMode(value: string | null): SearchMode {
  const normalized = (value ?? "").trim().toLowerCase();
  if (normalized === "keyword" || normalized === "semantic" || normalized === "hybrid") {
    return normalized;
  }
  return DEFAULT_SEARCH_MODE;
}

function readString(params: URLSearchParams, key: string): string {
  return params.get(key) ?? "";
}

/** Parse the Search page URL (q, mode, rerank and FR-5 filters) tolerantly. */
export function parseSearchUrl(params: URLSearchParams): SearchUrlState {
  const filters: SearchFilterState = {
    doc_type: readString(params, "doc_type"),
    status: readString(params, "status"),
    needs_review: readYesNo(params.get("needs_review")),
    supplier: readString(params, "supplier"),
    currency: readString(params, "currency"),
    has_findings: readYesNo(params.get("has_findings")),
    validation_rule: readString(params, "validation_rule"),
    invoice_date_from: readString(params, "invoice_date_from"),
    invoice_date_to: readString(params, "invoice_date_to"),
    total_min: readString(params, "total_min"),
    total_max: readString(params, "total_max"),
    batch_id: readString(params, "batch_id"),
    created_from: readString(params, "created_from"),
    created_to: readString(params, "created_to"),
  };
  return {
    q: readString(params, "q").trim(),
    mode: readMode(params.get("mode")),
    rerank: parseBoolParam(params.get("rerank")) === true,
    filters,
  };
}

/** Serialize Search page state back to URL params (defaults and empty filters omitted). */
export function serializeSearchUrl(state: SearchUrlState): URLSearchParams {
  const out = new URLSearchParams();
  const q = state.q.trim();
  if (q) out.set("q", q);
  if (state.mode !== DEFAULT_SEARCH_MODE) out.set("mode", state.mode);
  if (state.rerank) out.set("rerank", "true");
  for (const key of SEARCH_FILTER_KEYS) {
    const value = state.filters[key].trim();
    if (!value) continue;
    if (key === "needs_review" || key === "has_findings") {
      out.set(key, value === "yes" ? "true" : "false");
    } else {
      out.set(key, value);
    }
  }
  return out;
}

function numericOrString(value: string): number | string {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : value;
}

export interface BuildSearchParamsOptions {
  cursor?: string | null;
  limit?: number;
}

/** Convert URL state into the typed API query (cursor/limit added by the caller). */
export function buildSearchParams(
  state: SearchUrlState,
  options: BuildSearchParamsOptions = {},
): SearchParams {
  const params: SearchParams = {
    q: state.q.trim(),
    mode: state.mode,
    rerank: state.rerank,
  };
  const filters = state.filters;
  const trimmed = (value: string) => value.trim();

  if (trimmed(filters.doc_type)) params.doc_type = trimmed(filters.doc_type);
  if (trimmed(filters.status)) params.status = trimmed(filters.status);
  if (filters.needs_review) params.needs_review = filters.needs_review === "yes";
  if (trimmed(filters.supplier)) params.supplier = trimmed(filters.supplier);
  if (trimmed(filters.currency)) params.currency = trimmed(filters.currency);
  if (filters.has_findings) params.has_findings = filters.has_findings === "yes";
  if (trimmed(filters.validation_rule)) params.validation_rule = trimmed(filters.validation_rule);
  if (trimmed(filters.invoice_date_from)) params.invoice_date_from = trimmed(filters.invoice_date_from);
  if (trimmed(filters.invoice_date_to)) params.invoice_date_to = trimmed(filters.invoice_date_to);
  if (trimmed(filters.total_min)) params.total_min = numericOrString(trimmed(filters.total_min));
  if (trimmed(filters.total_max)) params.total_max = numericOrString(trimmed(filters.total_max));
  if (trimmed(filters.batch_id)) params.batch_id = trimmed(filters.batch_id);
  if (trimmed(filters.created_from)) params.created_from = trimmed(filters.created_from);
  if (trimmed(filters.created_to)) params.created_to = trimmed(filters.created_to);

  if (options.limit !== undefined) params.limit = options.limit;
  if (options.cursor) params.cursor = options.cursor;
  return params;
}

export function activeFilterCount(filters: SearchFilterState): number {
  let count = 0;
  for (const key of SEARCH_FILTER_KEYS) {
    if (filters[key].trim()) count += 1;
  }
  return count;
}

export interface FilterChip {
  key: keyof SearchFilterState;
  label: string;
  value: string;
}

/** Human-readable chips for every active filter, used above the results. */
export function filterChips(filters: SearchFilterState): FilterChip[] {
  const chips: FilterChip[] = [];
  const push = (key: keyof SearchFilterState, label: string, value: string) => {
    const trimmed = value.trim();
    if (trimmed) chips.push({ key, label, value: trimmed });
  };

  if (filters.doc_type.trim()) {
    chips.push({ key: "doc_type", label: "Type", value: docTypeLabel(filters.doc_type.trim()) });
  }
  if (filters.status.trim()) {
    chips.push({ key: "status", label: "Status", value: documentStatusLabel(filters.status.trim()) });
  }
  if (filters.needs_review) {
    chips.push({ key: "needs_review", label: "Needs review", value: filters.needs_review === "yes" ? "Yes" : "No" });
  }
  push("supplier", "Supplier", filters.supplier);
  push("currency", "Currency", filters.currency);
  if (filters.has_findings) {
    chips.push({
      key: "has_findings",
      label: "Findings",
      value: filters.has_findings === "yes" ? "With open findings" : "Without open findings",
    });
  }
  if (filters.validation_rule.trim()) {
    chips.push({ key: "validation_rule", label: "Rule", value: ruleLabel(filters.validation_rule.trim()) });
  }
  if (filters.invoice_date_from.trim()) {
    chips.push({ key: "invoice_date_from", label: "Invoice from", value: fmtDate(filters.invoice_date_from.trim()) });
  }
  if (filters.invoice_date_to.trim()) {
    chips.push({ key: "invoice_date_to", label: "Invoice to", value: fmtDate(filters.invoice_date_to.trim()) });
  }
  push("total_min", "Total min", filters.total_min);
  push("total_max", "Total max", filters.total_max);
  push("batch_id", "Batch", filters.batch_id);
  if (filters.created_from.trim()) {
    chips.push({ key: "created_from", label: "Created from", value: fmtDate(filters.created_from.trim()) });
  }
  if (filters.created_to.trim()) {
    chips.push({ key: "created_to", label: "Created to", value: fmtDate(filters.created_to.trim()) });
  }
  return chips;
}

/** Known document types and statuses for the filter selects. */
export const DOC_TYPE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = Object.entries(
  DOC_TYPE_LABELS,
).map(([value, label]) => ({ value, label }));

export const STATUS_OPTIONS: ReadonlyArray<{ value: string; label: string }> = Object.entries(
  DOCUMENT_STATUS_LABELS,
).map(([value, label]) => ({ value, label }));

export const RULE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = Object.entries(
  RULE_LABELS,
).map(([value, label]) => ({ value, label }));

export interface BreakdownEntry {
  key: keyof SearchScoreBreakdown;
  label: string;
  title: string;
  value: number;
  display: string;
}

const BREAKDOWN_META: Record<keyof SearchScoreBreakdown, { label: string; title: string }> = {
  bm25: { label: "Keyword score", title: "Keyword score (BM25)" },
  vector: { label: "Meaning score", title: "Meaning score (vector similarity)" },
  rrf: { label: "Combined score", title: "Combined score (reciprocal rank fusion, RRF)" },
  rerank: { label: "Rerank score", title: "Rerank score (cross-encoder)" },
};

const BREAKDOWN_ORDER: readonly (keyof SearchScoreBreakdown)[] = ["bm25", "vector", "rrf", "rerank"];

/** Non-null score signals in a stable order, formatted for tooltips/chips. */
export function breakdownEntries(
  breakdown: SearchScoreBreakdown | null | undefined,
): BreakdownEntry[] {
  if (!breakdown) return [];
  const entries: BreakdownEntry[] = [];
  for (const key of BREAKDOWN_ORDER) {
    const value = breakdown[key];
    if (value === null || value === undefined || !Number.isFinite(value)) continue;
    entries.push({
      key,
      label: BREAKDOWN_META[key].label,
      title: BREAKDOWN_META[key].title,
      value,
      display: fmtNumber(value, 4),
    });
  }
  return entries;
}

/** Words from the submitted query used to highlight snippet matches. */
export function queryTerms(query: string): string[] {
  const tokens = query
    .replace(/["'()]/g, " ")
    .split(/\s+/)
    .map((token) => token.replace(/^[,.;:!?]+|[,.;:!?]+$/g, ""))
    .filter((token) => token.length > 0);
  const meaningful = tokens.filter((token) => token.length >= 2);
  const source = meaningful.length > 0 ? meaningful : tokens;
  return Array.from(new Set(source));
}

export function resultCountLabel(total: number): string {
  return total === 1 ? "1 result" : `${fmtNumber(total)} results`;
}

/** Search duration with a readable sub-millisecond floor ("<1 ms"). */
export function searchDurationLabel(tookMs: number | null | undefined): string {
  if (tookMs === null || tookMs === undefined || !Number.isFinite(tookMs) || tookMs < 0) {
    return fmtDurationMs(tookMs);
  }
  if (tookMs < 1) return "<1 ms";
  return fmtDurationMs(tookMs);
}
