/**
 * In-browser demo implementation of `LedgerApi` (Plan 5, ADR-0004).
 *
 * Everything is answered from a cloned snapshot plus a mutable, persisted
 * `DemoState` (localStorage key `ledgerlens.demo.v1`). No network calls are
 * made after the snapshot is loaded; uploads, corrections, findings, approval,
 * reconciliation, reprocessing and exports act on the local copy.
 *
 * Documented demo simplifications (kept honest in the UI via `degraded` flags
 * and error messages):
 * - Uploaded / reprocessed documents run a deterministic ~2.8 s simulated
 *   pipeline (staged progress, synthetic extraction, optional failure for
 *   suspicious file names like `truncated.pdf`). Reprocessing always completes.
 * - The mini re-validator only recomputes MISSING_REQUIRED_FIELD,
 *   TOTAL_MISMATCH, SUBTOTAL_MISMATCH, LINE_ITEM_MATH and CROSS_DOC_MISMATCH;
 *   other rule codes from the snapshot are preserved untouched.
 * - Duplicate upload detection uses name|size|lastModified (no SHA-256) and
 *   only matches files uploaded in this browser. It never matches snapshot docs.
 * - Search is MiniSearch keyword search + precomputed semantic/hybrid presets
 *   for the curated demo queries; unknown semantic queries fall back to
 *   keyword with `degraded: true`. Reranking is not available.
 * - XLSX export is not generated client-side (CSV and JSON are).
 */
import type { DownloadResult, LedgerApi } from "../data/DataContext";
import { APP_BASE } from "../data/mode";
import { ApiError } from "../lib/api-error";
import type {
  ApproveOut,
  AutoReconcileIn,
  AutoReconcileOut,
  DocumentDetail,
  DocumentHistory,
  DocumentList,
  DocumentListParams,
  DocumentPagesOut,
  DocumentSummary,
  DocumentTextOut,
  EvidenceEntry,
  ExportIn,
  Extraction,
  ExtractionPatch,
  Finding,
  FindingOut,
  FindingResolveIn,
  HealthOut,
  InvoiceData,
  JobList,
  JobListParams,
  JobOut,
  JobReprocessOut,
  LlmProviderSettings,
  LlmProviderTestResult,
  PageOut,
  ReadyOut,
  ReconciliationIn,
  ReconciliationList,
  ReconciliationListParams,
  ReconciliationOut,
  RecordOut,
  ReprocessFailedOut,
  ReprocessOut,
  RevalidateOut,
  SearchItem,
  SearchParams,
  SearchResponse,
  StatusOut,
  StatsOverview,
  StatsTimeseries,
  SystemInfo,
  VersionOut,
} from "../types";
import {
  decodeDemoCursor,
  encodeDemoCursor,
  buildSearchIndex,
  keywordSearch,
  makeSnippet,
  normalizeQuery,
  rrfFuse,
  DEFAULT_SEARCH_LIMIT,
  MAX_SEARCH_LIMIT,
  type DemoSearchIndex,
} from "./search";
import {
  DEMO_STATE_KEY,
  DEMO_STATE_VERSION,
  type DemoCounters,
  type DemoSim,
  type DemoSnapshot,
  type DemoState,
} from "./snapshot";
import {
  ValidationError,
  addDiff,
  buildDrafts,
  compareRecords,
  emptyDiff,
  isBlockingFinding,
  isSpreadsheetDoc,
  normalizeIsoDate,
  normalizeKey,
  normalizeOptionalText,
  normalizePatchLineItems,
  reconciliationMatchScore,
  roundTo,
  syncRecordFindings,
  toNumber,
  type LineItemPatch,
} from "./validate";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const QUEUE_MS = 400;
const PROCESS_MS = 2800;
const REPROCESS_MS = 2400;

const DOCUMENT_TYPES = ["invoice", "receipt", "spreadsheet_invoice", "other", "unknown"];
const SORT_KEYS = [
  "created_at",
  "updated_at",
  "total",
  "supplier_name",
  "invoice_date",
  "status",
  "filename",
] as const;
type SortKey = (typeof SORT_KEYS)[number];

const EXTENSION_MIME: Record<string, string> = {
  ".pdf": "application/pdf",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".png": "image/png",
  ".tif": "image/tiff",
  ".tiff": "image/tiff",
  ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  ".xls": "application/vnd.ms-excel",
  ".csv": "text/csv",
};
// Backend joins sorted(EXTENSION_FORMAT) in its unsupported-type message.
const SUPPORTED_EXTENSIONS_TEXT = Object.keys(EXTENSION_MIME).sort().join(", ");

const MANUAL_TEXT_LIMITS: Record<string, number> = {
  invoice_number: 128,
  supplier_name: 255,
  customer_name: 255,
  supplier_address: 500,
  customer_address: 500,
  supplier_tax_id: 64,
};
const MANUAL_DATES = new Set(["invoice_date", "due_date"]);
const MANUAL_MONEY = new Set(["subtotal", "tax", "total"]);
const MANUAL_SCALARS = new Set([
  "document_type",
  "invoice_number",
  "invoice_date",
  "due_date",
  "supplier_name",
  "supplier_address",
  "supplier_tax_id",
  "customer_name",
  "customer_address",
  "currency",
  "subtotal",
  "tax",
  "total",
]);
const LINE_ITEM_KEYS = ["description", "quantity", "unit_price", "tax_rate", "amount"] as const;

export interface DemoApiOptions {
  /** Storage override. `null` disables persistence (tests); omit for localStorage. */
  storage?: Storage | null;
  /** Clock override in epoch ms (tests use fake timers or a manual clock). */
  now?: () => number;
  /** Base URL override for asset helpers (defaults to Vite `APP_BASE`). */
  baseUrl?: string;
}

// ---------------------------------------------------------------------------
// Generic helpers
// ---------------------------------------------------------------------------

function deepClone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function iso(ms: number): string {
  return new Date(ms).toISOString();
}

/**
 * DocumentSummary has no `updated_at` on the wire; the store keeps it as an
 * internal extra field so `sort=updated_at` and StatusOut.updated_at behave.
 */
type StoredDoc = DocumentSummary & { updated_at?: string };

function docUpdatedAt(doc: DocumentSummary): string {
  return (doc as StoredDoc).updated_at ?? doc.created_at;
}

function setDocUpdatedAt(doc: DocumentSummary, stamp: string): void {
  (doc as StoredDoc).updated_at = stamp;
}

function errorOf(status: number, code: string, message: string, details?: unknown): ApiError {
  return new ApiError(message, { status, code, details });
}

function fieldError(field: string, message: string): ApiError {
  return errorOf(422, "VALIDATION_ERROR", `Invalid value for '${field}': ${message}`, [
    { field, message },
  ]);
}

function joinAssetUrl(base: string, relative: string): string {
  const prefix = base.endsWith("/") ? base : `${base}/`;
  return `${prefix}demo/${relative.replace(/^\/+/, "")}`;
}

function resolveStorage(options: DemoApiOptions): Storage | null {
  if (options.storage !== undefined) return options.storage;
  try {
    if (typeof globalThis !== "undefined" && "localStorage" in globalThis) {
      return globalThis.localStorage ?? null;
    }
  } catch {
    // Access to localStorage can throw (privacy mode / sandboxed iframes).
  }
  return null;
}

function defaultCounters(): DemoCounters {
  return { finding: 1, event: 1, job: 1, reconciliation: 1, document: 1, chunk: 1, batch: 1 };
}

/** Derive a mutable state from the snapshot (fresh counters, empty sims). */
function stateFromSnapshot(snapshot: DemoSnapshot): DemoState {
  const documents = deepClone(snapshot.documents ?? []);
  const details = deepClone(snapshot.details ?? {});
  const pages = deepClone(snapshot.pages ?? {});
  const texts = deepClone(snapshot.texts ?? {});
  const histories = deepClone(snapshot.histories ?? {});
  const reconciliations = deepClone(snapshot.reconciliations ?? []);
  const jobs = deepClone(snapshot.jobs ?? []);
  const chunks = deepClone(snapshot.search_chunks ?? []);
  const counters = defaultCounters();
  let maxFinding = 0;
  let maxEvent = 0;
  let maxChunk = 0;
  for (const history of Object.values(histories)) {
    for (const finding of history.findings ?? []) {
      if (typeof finding.id === "number" && finding.id > maxFinding) maxFinding = finding.id;
    }
    for (const event of history.events ?? []) {
      if (typeof event.id === "number" && event.id > maxEvent) maxEvent = event.id;
    }
  }
  for (const chunk of chunks) {
    if (typeof chunk.id === "number" && chunk.id > maxChunk) maxChunk = chunk.id;
  }
  counters.finding = maxFinding + 1;
  counters.event = maxEvent + 1;
  counters.chunk = maxChunk + 1;
  return {
    version: DEMO_STATE_VERSION,
    documents,
    details,
    pages,
    texts,
    histories,
    reconciliations,
    jobs,
    chunks,
    sims: {},
    counters,
    upload_keys: {},
    batches: {},
  };
}

function loadState(storage: Storage | null, snapshot: DemoSnapshot): DemoState | null {
  if (!storage) return null;
  let raw: string | null = null;
  try {
    raw = storage.getItem(DEMO_STATE_KEY);
  } catch {
    return null;
  }
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<DemoState> | null;
    if (
      !parsed ||
      typeof parsed !== "object" ||
      parsed.version !== DEMO_STATE_VERSION ||
      !Array.isArray(parsed.documents) ||
      !parsed.details ||
      typeof parsed.details !== "object" ||
      !parsed.histories ||
      typeof parsed.histories !== "object" ||
      !parsed.texts ||
      typeof parsed.texts !== "object" ||
      !Array.isArray(parsed.reconciliations) ||
      !Array.isArray(parsed.jobs) ||
      !Array.isArray(parsed.chunks)
    ) {
      return null;
    }
    const fresh = stateFromSnapshot(snapshot);
    return {
      ...fresh,
      documents: parsed.documents,
      details: parsed.details,
      pages: parsed.pages && typeof parsed.pages === "object" ? parsed.pages : {},
      texts: parsed.texts,
      histories: parsed.histories,
      reconciliations: parsed.reconciliations,
      jobs: parsed.jobs,
      chunks: parsed.chunks,
      sims: parsed.sims && typeof parsed.sims === "object" ? parsed.sims : {},
      counters: { ...fresh.counters, ...(parsed.counters ?? {}) },
      upload_keys:
        parsed.upload_keys && typeof parsed.upload_keys === "object" ? parsed.upload_keys : {},
      batches: parsed.batches && typeof parsed.batches === "object" ? parsed.batches : {},
    };
  } catch {
    return null;
  }
}

interface FilterValues {
  doc_type?: string | null;
  status?: string | null;
  needs_review?: boolean | null;
  supplier?: string | null;
  currency?: string | null;
  invoice_date_from?: string | null;
  invoice_date_to?: string | null;
  total_min?: number | string | null;
  total_max?: number | string | null;
  created_from?: string | null;
  created_to?: string | null;
  batch_id?: string | null;
  validation_rule?: string | null;
  has_findings?: boolean | null;
}

function dayStartMs(value: string): number | null {
  const isoDate = normalizeIsoDate(value);
  if (!isoDate) return null;
  const ms = Date.parse(`${isoDate}T00:00:00.000Z`);
  return Number.isNaN(ms) ? null : ms;
}

function matchesFilters(doc: DocumentSummary, findings: Finding[], filters: FilterValues): boolean {
  if (filters.doc_type && doc.doc_type !== filters.doc_type) return false;
  if (filters.status && doc.status !== filters.status) return false;
  if (
    filters.needs_review !== null &&
    filters.needs_review !== undefined &&
    doc.needs_review !== filters.needs_review
  ) {
    return false;
  }
  if (filters.batch_id && doc.batch_id !== filters.batch_id) return false;
  if (filters.created_from) {
    const from = dayStartMs(filters.created_from);
    if (from !== null && Date.parse(doc.created_at) < from) return false;
  }
  if (filters.created_to) {
    const to = dayStartMs(filters.created_to);
    if (to !== null && !(Date.parse(doc.created_at) < to + 24 * 60 * 60 * 1000)) return false;
  }
  if (filters.supplier) {
    const needle = normalizeKey(filters.supplier);
    if (needle) {
      const haystack = normalizeKey(doc.supplier_name) ?? "";
      if (!haystack.includes(needle)) return false;
    }
  }
  if (filters.currency) {
    if ((doc.currency ?? "").toUpperCase() !== filters.currency.trim().toUpperCase()) return false;
  }
  if (filters.invoice_date_from) {
    const isoDate = normalizeIsoDate(filters.invoice_date_from);
    if (isoDate && (!doc.invoice_date || doc.invoice_date < isoDate)) return false;
  }
  if (filters.invoice_date_to) {
    const isoDate = normalizeIsoDate(filters.invoice_date_to);
    if (isoDate && (!doc.invoice_date || doc.invoice_date > isoDate)) return false;
  }
  if (
    filters.total_min !== null &&
    filters.total_min !== undefined &&
    filters.total_min !== ""
  ) {
    const min = toNumber(filters.total_min);
    if (min !== null && (doc.total === null || doc.total === undefined || doc.total < min)) {
      return false;
    }
  }
  if (
    filters.total_max !== null &&
    filters.total_max !== undefined &&
    filters.total_max !== ""
  ) {
    const max = toNumber(filters.total_max);
    if (max !== null && (doc.total === null || doc.total === undefined || doc.total > max)) {
      return false;
    }
  }
  if (filters.has_findings !== null && filters.has_findings !== undefined) {
    const anyOpen = findings.some((finding) => finding.status === "open");
    if (filters.has_findings !== anyOpen) return false;
  }
  if (filters.validation_rule) {
    if (
      !findings.some(
        (finding) => finding.status === "open" && finding.rule_code === filters.validation_rule,
      )
    ) {
      return false;
    }
  }
  return true;
}

function pageBounds(
  limitRaw: number | null | undefined,
  offsetRaw: number | null | undefined,
  defaultLimit: number,
  maxLimit: number,
): { limit: number; offset: number } {
  const parsedLimit =
    limitRaw === null || limitRaw === undefined ? Number.NaN : Math.floor(Number(limitRaw));
  const limit = Number.isFinite(parsedLimit)
    ? Math.min(maxLimit, Math.max(1, parsedLimit))
    : defaultLimit;
  const parsedOffset =
    offsetRaw === null || offsetRaw === undefined ? Number.NaN : Math.floor(Number(offsetRaw));
  const offset = Number.isFinite(parsedOffset) ? Math.max(0, parsedOffset) : 0;
  return { limit, offset };
}

function compareSortValues(
  a: DocumentSummary,
  b: DocumentSummary,
  sort: SortKey,
  order: "asc" | "desc",
): number {
  const av = sort === "updated_at" ? docUpdatedAt(a) : (a as unknown as Record<string, unknown>)[sort];
  const bv = sort === "updated_at" ? docUpdatedAt(b) : (b as unknown as Record<string, unknown>)[sort];
  const aNull = av === null || av === undefined;
  const bNull = bv === null || bv === undefined;
  if (aNull && bNull) return 0;
  if (aNull) return 1; // nulls last in both directions (mirrors SQL nulls_last)
  if (bNull) return -1;
  let cmp: number;
  if (typeof av === "number" && typeof bv === "number") cmp = av - bv;
  else {
    const left = String(av);
    const right = String(bv);
    cmp = left < right ? -1 : left > right ? 1 : 0;
  }
  if (cmp === 0) return 0;
  return order === "asc" ? cmp : -cmp;
}

function compareIds(a: string, b: string, order: "asc" | "desc"): number {
  if (a === b) return 0;
  const cmp = a < b ? -1 : 1;
  return order === "asc" ? cmp : -cmp;
}

function percentile(sorted: number[], p: number): number | null {
  if (!sorted.length) return null;
  if (sorted.length === 1) return sorted[0];
  const pos = (sorted.length - 1) * p;
  const lower = Math.floor(pos);
  const upper = Math.ceil(pos);
  const weight = pos - lower;
  return sorted[lower] + (sorted[upper] - sorted[lower]) * weight;
}

function sanitizeUploadName(original: string | null | undefined): { name: string; ext: string } {
  const parts = (original ?? "")
    .trim()
    .replace(/\\/g, "/")
    .split("/")
    .filter(Boolean);
  let base = parts.pop() ?? "";
  if (!base) base = "upload.bin";
  const extOf = (value: string): string => {
    const index = value.lastIndexOf(".");
    return index > 0 ? value.slice(index).toLowerCase() : "";
  };
  let ext = extOf(base);
  if (base.length > 255) {
    if (ext && ext.length <= 16) base = base.slice(0, 255 - ext.length) + ext;
    else base = base.slice(0, 255);
    ext = extOf(base);
  }
  return { name: base, ext };
}

function uploadFailureFor(name: string, ext: string): { code: string; message: string } | null {
  const suspicious = /(corrupt|truncated|encrypted|broken|invalid|damaged)/i.test(name);
  if (!suspicious) return null;
  if (ext === ".pdf") {
    return {
      code: "UNREADABLE_PDF",
      message: `'${name}' could not be read as a PDF — it may be damaged, truncated or encrypted.`,
    };
  }
  if (ext === ".xlsx" || ext === ".xls" || ext === ".csv") {
    return {
      code: "UNREADABLE_SHEET",
      message: `'${name}' could not be read as a spreadsheet — it may be damaged or corrupt.`,
    };
  }
  return {
    code: "UNREADABLE_IMAGE",
    message: `'${name}' could not be read as an image — it may be damaged or corrupt.`,
  };
}

function progressFor(elapsed: number, duration: number): { stage: string; progress: number } {
  const active = Math.max(1, duration - QUEUE_MS);
  const p = Math.min(1, Math.max(0, (elapsed - QUEUE_MS) / active));
  if (p < 0.45) {
    return { stage: "extracting_text", progress: 5 + Math.floor((44 * p) / 0.45) };
  }
  if (p < 0.7) {
    return { stage: "extracting_fields", progress: 50 + Math.floor((29 * (p - 0.45)) / 0.25) };
  }
  if (p < 0.85) {
    return { stage: "validating", progress: 80 + Math.floor((9 * (p - 0.7)) / 0.15) };
  }
  return { stage: "indexing", progress: 90 + Math.floor((9 * (p - 0.85)) / 0.15) };
}

// ---------------------------------------------------------------------------
// Factory
// ---------------------------------------------------------------------------

export function createDemoApiFromSnapshot(
  snapshot: DemoSnapshot,
  options: DemoApiOptions = {},
): LedgerApi {
  const pristine = deepClone(snapshot);
  const clock = options.now ?? (() => Date.now());
  const baseUrl = options.baseUrl ?? APP_BASE;
  const storage = resolveStorage(options);

  let state: DemoState = loadState(storage, pristine) ?? stateFromSnapshot(pristine);
  let revision = 1;
  let cachedIndex: DemoSearchIndex | null = null;
  let cachedIndexRevision = -1;

  function bump(): void {
    revision += 1;
  }

  function persist(): void {
    if (!storage) return;
    try {
      storage.setItem(DEMO_STATE_KEY, JSON.stringify(state));
    } catch {
      // Quota / privacy errors: in-memory state still works for this session.
    }
  }

  function commit(): void {
    bump();
    persist();
  }

  function nowIso(): string {
    return iso(clock());
  }

  // ---- lookups -----------------------------------------------------------

  function findDoc(id: string): DocumentSummary | undefined {
    return state.documents.find((doc) => doc.id === id);
  }

  function requireDoc(id: string): DocumentSummary {
    const doc = findDoc(id);
    if (!doc) throw errorOf(404, "NOT_FOUND", "Document not found");
    return doc;
  }

  function findingsOf(id: string): Finding[] {
    return state.histories[id]?.findings ?? [];
  }

  function setFindings(id: string, findings: Finding[]): void {
    const history = state.histories[id];
    if (history) history.findings = findings;
    const detail = state.details[id];
    if (!detail) return;
    detail.findings = findings.filter((finding) => finding.record_index === 0);
    for (const record of detail.records ?? []) {
      record.findings = findings.filter(
        (finding) => finding.record_index === record.record_index,
      );
    }
    detail.extraction =
      detail.records?.find((record) => record.record_index === 0)?.extraction ??
      detail.records?.[0]?.extraction ??
      detail.extraction ??
      null;
  }

  function syncDetailSummary(id: string): void {
    const doc = findDoc(id);
    const detail = state.details[id];
    if (doc && detail) Object.assign(detail, doc);
  }

  function extractionOf(id: string): Extraction | null {
    const detail = state.details[id];
    if (!detail) return null;
    const primary =
      (detail.records ?? []).find((record) => record.record_index === 0) ?? detail.records?.[0];
    return primary?.extraction ?? detail.extraction ?? null;
  }

  function refreshSummary(id: string): void {
    const doc = findDoc(id);
    const detail = state.details[id];
    if (!doc || !detail) return;
    const extraction = extractionOf(id);
    const data = extraction?.data;
    if (data) {
      doc.invoice_number = data.invoice_number ?? null;
      doc.supplier_name = data.supplier_name ?? null;
      doc.invoice_date = data.invoice_date ?? null;
      doc.currency = data.currency ?? null;
      doc.total = toNumber(data.total);
      if (data.document_type) doc.doc_type = String(data.document_type);
    }
    syncDetailSummary(id);
  }

  function docDetail(id: string): DocumentDetail {
    const summary = requireDoc(id);
    const detail = state.details[id];
    const findings = findingsOf(id);
    const records: RecordOut[] = (detail?.records ?? []).map((record) => ({
      record_index: record.record_index,
      extraction: deepClone(record.extraction),
      findings: deepClone(findings.filter((f) => f.record_index === record.record_index)),
    }));
    const extraction = records.find((r) => r.record_index === 0)?.extraction ?? null;
    return {
      ...deepClone(summary),
      extraction: deepClone(extraction),
      findings: deepClone(findings.filter((f) => f.record_index === 0)),
      records,
    };
  }

  // ---- history / events / versions --------------------------------------

  function ensureHistory(id: string): DocumentHistory {
    let history = state.histories[id];
    if (!history) {
      history = { document_id: id, versions: [], events: [], findings: [] };
      state.histories[id] = history;
    }
    return history;
  }

  function appendEvent(
    id: string,
    eventType: string,
    detail: Record<string, unknown>,
    actor = "user",
  ): void {
    const history = ensureHistory(id);
    history.events.push({
      id: state.counters.event++,
      at: nowIso(),
      actor,
      event_type: eventType,
      detail: deepClone(detail),
    });
  }

  function appendVersion(id: string, extraction: Extraction, createdBy: string): void {
    const history = ensureHistory(id);
    for (const version of history.versions) version.is_current = false;
    const versionRow: VersionOut = {
      version: extraction.version,
      origin: extraction.origin,
      provider: extraction.provider,
      model: extraction.model,
      prompt_version: extraction.prompt_version,
      runtime_ms: extraction.runtime_ms,
      raw_response_digest: extraction.raw_response_digest,
      is_current: true,
      created_at: extraction.created_at,
      created_by: createdBy,
      data: deepClone(extraction.data) as unknown as Record<string, unknown>,
      confidence: deepClone(extraction.confidence) as unknown as Record<string, unknown>,
    };
    history.versions.push(versionRow);
  }

  // ---- review state / revalidation --------------------------------------

  function applyReviewState(id: string): void {
    const doc = findDoc(id);
    if (!doc) return;
    const blocking = findingsOf(id).some(isBlockingFinding);
    doc.needs_review = blocking;
    if (blocking) doc.review_status = "pending";
    else if (doc.review_status !== "approved") doc.review_status = "auto_approved";
    setDocUpdatedAt(doc, nowIso());
    syncDetailSummary(id);
  }

  interface RevalidationResult {
    records: number;
    findings: number;
    diff: Record<string, number>;
    needs_review: boolean;
    review_status: string;
    near_duplicate: boolean;
  }

  function revalidateInternal(id: string): RevalidationResult {
    const doc = requireDoc(id);
    const detail = state.details[id];
    const records = detail?.records ?? [];
    const total = emptyDiff();
    let draftCount = 0;
    const stamp = nowIso();
    for (const record of records) {
      const extraction = record.extraction;
      if (!extraction || !extraction.data) continue;
      const drafts = buildDrafts(id, record.record_index, extraction.data, state.reconciliations);
      draftCount += drafts.length;
      const result = syncRecordFindings(
        findingsOf(id),
        record.record_index,
        drafts,
        () => state.counters.finding++,
        stamp,
        extraction.version,
      );
      setFindings(id, result.findings);
      addDiff(total, result.diff);
    }
    applyReviewState(id);
    return {
      records: records.length,
      findings: draftCount,
      diff: { ...total },
      needs_review: doc.needs_review,
      review_status: doc.review_status,
      near_duplicate: doc.is_near_duplicate,
    };
  }

  function runValidation(id: string, actor: string, atIso: string): RevalidationResult {
    const result = revalidateInternal(id);
    appendEvent(
      id,
      "validation.revalidated",
      {
        records: result.records,
        findings: result.findings,
        diff: result.diff,
        needs_review: result.needs_review,
        review_status: result.review_status,
        near_duplicate: result.near_duplicate,
        at: atIso,
      },
      actor,
    );
    return result;
  }

  // ---- synthetic extraction for uploads / reprocessed failed docs -------

  function buildSyntheticExtraction(
    version: number,
    data: InvoiceData,
    createdAt: string,
  ): Extraction {
    const confidence: Record<string, number> = {};
    const evidence: Record<string, EvidenceEntry[]> = {};
    const scalarKeys: Array<keyof InvoiceData> = [
      "document_type",
      "invoice_number",
      "invoice_date",
      "due_date",
      "supplier_name",
      "supplier_address",
      "supplier_tax_id",
      "customer_name",
      "customer_address",
      "currency",
      "subtotal",
      "tax",
      "total",
    ];
    for (const key of scalarKeys) {
      const value = data[key];
      if (value === null || value === undefined || value === "") {
        confidence[key] = 0;
      } else {
        confidence[key] = 0.95;
        evidence[key] = [
          {
            page: 1,
            bbox: [0, 0, 0, 0],
            snippet: `${key}: ${String(value)}`,
            source: "text",
            via: "deterministic",
          },
        ];
      }
    }
    confidence.line_items = 0.95;
    confidence.overall = 0.95;
    const lineItemConfidence = (data.line_items ?? []).map(() => ({
      description: 0.95,
      quantity: 0.95,
      unit_price: 0.95,
      tax_rate: 0.95,
      amount: 0.95,
    }));
    return {
      version,
      origin: "extracted",
      provider: "deterministic",
      model: null,
      prompt_version: null,
      runtime_ms: null,
      raw_response_digest: null,
      data,
      confidence,
      evidence,
      line_item_confidence: lineItemConfidence,
      warnings: [],
      created_at: createdAt,
    };
  }

  function syntheticDataset(
    sim: DemoSim,
  ): { data: InvoiceData; text: string } {
    const ext = sim.extension.toLowerCase();
    const isSheet = ext === ".csv" || ext === ".xls" || ext === ".xlsx";
    const stem = sim.filename.replace(/\.[^.]+$/, "");
    const cleaned = stem.replace(/[._-]+/g, " ").replace(/\s+/g, " ").trim();
    const supplier = cleaned
      ? cleaned.replace(/\b\w/g, (char) => char.toUpperCase())
      : "Demo Supplier";
    const invoiceNumber = `DEMO-${String(sim.seq).padStart(4, "0")}`;
    const invoiceDate = iso(clock()).slice(0, 10);
    const data: InvoiceData = {
      document_type: isSheet ? "spreadsheet_invoice" : "invoice",
      invoice_number: invoiceNumber,
      invoice_date: invoiceDate,
      due_date: null,
      supplier_name: supplier,
      customer_name: "Demo Customer",
      supplier_address: null,
      customer_address: null,
      supplier_tax_id: null,
      customer_tax_id: null,
      currency: "USD",
      subtotal: 100,
      tax: 10,
      total: 110,
      line_items: [
        {
          line_no: 1,
          description: "Demo line item",
          quantity: 1,
          unit_price: 100,
          tax_rate: 10,
          amount: 100,
        },
      ],
    };
    const text = [
      "INVOICE",
      `Invoice No: ${invoiceNumber}`,
      `Invoice Date: ${invoiceDate}`,
      `Supplier: ${supplier}`,
      "Customer: Demo Customer",
      "Currency: USD",
      "Description | Qty | Unit Price | Amount",
      "Demo line item | 1 | 100.00 | 100.00",
      "Subtotal: 100.00",
      "Tax: 10.00",
      "Total: 110.00",
    ].join("\n");
    return { data, text };
  }

  // ---- simulation engine (elapsed-time based, deterministic) ------------

  function finishSim(sim: DemoSim, doc: DocumentSummary, job: JobOut | undefined, now: number): void {
    const stamp = iso(now);
    const startedIso = iso(sim.started_at + QUEUE_MS);
    const finishedJob = (status: string): void => {
      if (!job) return;
      job.status = status;
      job.started_at = job.started_at ?? startedIso;
      job.finished_at = stamp;
      job.worker = "demo-worker";
    };
    const processingMs = Math.max(1, Math.round(now - sim.started_at));

    if (sim.outcome === "fail") {
      doc.status = "failed";
      doc.stage = "failed";
      doc.progress = 0;
      doc.error_code = sim.error_code;
      doc.error_message = sim.error_message;
      doc.completed_at = null;
      doc.processing_ms = processingMs;
      doc.needs_review = false;
      doc.review_status = "pending";
      setDocUpdatedAt(doc, stamp);
      if (job) {
        finishedJob("failed");
        job.error_code = sim.error_code;
        job.error_message = sim.error_message;
      }
      appendEvent(
        doc.id,
        "document.failed",
        { code: sim.error_code, message: sim.error_message },
        "system",
      );
      syncDetailSummary(doc.id);
      return;
    }

    const detail = state.details[doc.id] ?? {
      ...deepClone(doc),
      extraction: null,
      findings: [],
      records: [],
    };
    state.details[doc.id] = detail;
    ensureHistory(doc.id);

    const existingExtraction = extractionOf(doc.id);
    doc.status = "completed";
    doc.stage = "done";
    doc.progress = 100;
    doc.error_code = null;
    doc.error_message = null;
    doc.completed_at = stamp;
    doc.processing_ms = processingMs;
    doc.needs_review = false;
    setDocUpdatedAt(doc, stamp);
    finishedJob("succeeded");
    if (job) {
      job.error_code = null;
      job.error_message = null;
    }

    let version = 1;
    if (!existingExtraction) {
      const dataset = syntheticDataset(sim);
      const extraction = buildSyntheticExtraction(1, dataset.data, stamp);
      const chars = dataset.text.length;
      const pageOut: PageOut = {
        page_no: 1,
        width: 612,
        height: 792,
        source: "text",
        char_count: chars,
        mean_conf: null,
        quality: {},
        blocks_count: 0,
        has_image: false,
      };
      state.pages[doc.id] = { document_id: doc.id, pages: [pageOut] };
      state.texts[doc.id] = {
        document_id: doc.id,
        page_count: 1,
        char_count: chars,
        text: dataset.text,
        pages: [{ page_no: 1, source: "text", text: dataset.text, char_count: chars }],
      };
      state.chunks.push({
        id: state.counters.chunk++,
        document_id: doc.id,
        chunk_index: 0,
        page_no: 1,
        text: dataset.text,
      });
      detail.records = [{ record_index: 0, extraction, findings: [] }];
      detail.extraction = extraction;
      doc.page_count = 1;
      doc.sheet_count = null;
      doc.has_text_layer = true;
      doc.ocr_used = false;
      doc.ocr_pages = 0;
      doc.language = "en";
      doc.doc_type = dataset.data.document_type;
      appendVersion(doc.id, extraction, "system");
    } else {
      // Reprocess of an extracted document: create a new version (data preserved
      // in the demo so manual corrections are not lost) and re-validate.
      const history = ensureHistory(doc.id);
      version = Math.max(1, ...history.versions.map((v) => v.version), existingExtraction.version) + 1;
      const extraction: Extraction = {
        ...deepClone(existingExtraction),
        version,
        origin: "extracted",
        provider: "deterministic",
        model: null,
        prompt_version: null,
        runtime_ms: null,
        raw_response_digest: null,
        created_at: stamp,
      };
      const primary = (detail.records ?? []).find((record) => record.record_index === 0);
      if (primary) primary.extraction = extraction;
      if ((detail.records ?? []).length === 0) {
        detail.records = [{ record_index: 0, extraction, findings: [] }];
      }
      detail.extraction = extraction;
      appendVersion(doc.id, extraction, "system");
    }

    refreshSummary(doc.id);
    const revalidation = revalidateInternal(doc.id);
    appendEvent(
      doc.id,
      "extraction.created",
      {
        version,
        origin: "extracted",
        provider: "deterministic",
        findings: revalidation.findings,
        records: revalidation.records,
      },
      "system",
    );
    appendEvent(
      doc.id,
      "document.completed",
      {
        version,
        origin: "extracted",
        provider: "deterministic",
        findings: revalidation.findings,
        needs_review: doc.needs_review,
        records: revalidation.records,
        near_duplicate: false,
        processing_ms: processingMs,
      },
      "system",
    );
    syncDetailSummary(doc.id);
  }

  function advanceSims(now: number): boolean {
    let changed = false;
    for (const sim of Object.values(state.sims)) {
      const doc = findDoc(sim.document_id);
      if (!doc) {
        delete state.sims[sim.document_id];
        changed = true;
        continue;
      }
      const job = state.jobs.find((row) => row.id === sim.job_id);
      const elapsed = now - sim.started_at;
      if (elapsed < QUEUE_MS) continue;
      if (elapsed < sim.duration_ms) {
        const { stage, progress } = progressFor(elapsed, sim.duration_ms);
        if (
          doc.status !== "processing" ||
          doc.stage !== stage ||
          doc.progress !== progress ||
          job?.status !== "running"
        ) {
          changed = true;
          doc.status = "processing";
          doc.stage = stage;
          doc.progress = progress;
          setDocUpdatedAt(doc, iso(now));
          if (job) {
            job.status = "running";
            job.started_at = job.started_at ?? iso(sim.started_at + QUEUE_MS);
            job.worker = "demo-worker";
          }
          syncDetailSummary(doc.id);
        }
        continue;
      }
      finishSim(sim, doc, job, now);
      delete state.sims[sim.document_id];
      changed = true;
    }
    return changed;
  }

  function advanceAll(): void {
    if (Object.keys(state.sims).length === 0) return;
    if (advanceSims(clock())) commit();
  }

  function createJob(docId: string, type: string, now: string): JobOut {
    const job: JobOut = {
      id: `demo-job-${state.counters.job++}`,
      document_id: docId,
      type,
      status: "queued",
      attempt: 1,
      max_attempts: 3,
      queue: "doc",
      worker: null,
      error_code: null,
      error_message: null,
      queued_at: now,
      started_at: null,
      finished_at: null,
    };
    state.jobs.push(job);
    return job;
  }

  function startReprocess(
    doc: DocumentSummary,
    sourceJobId: string | null,
    bulk: boolean,
  ): JobOut {
    const nowMs = clock();
    const stamp = iso(nowMs);
    doc.status = "queued";
    doc.stage = "queued";
    doc.progress = 0;
    doc.review_status = "pending";
    doc.error_code = null;
    doc.error_message = null;
    doc.completed_at = null;
    doc.processing_ms = null;
    setDocUpdatedAt(doc, stamp);
    syncDetailSummary(doc.id);
    const job = createJob(doc.id, "reprocess", stamp);
    const seq = state.counters.document++;
    state.sims[doc.id] = {
      document_id: doc.id,
      job_id: job.id,
      kind: "reprocess",
      started_at: nowMs,
      duration_ms: REPROCESS_MS,
      outcome: "complete",
      error_code: null,
      error_message: null,
      filename: doc.filename,
      extension: doc.extension,
      size_bytes: doc.size_bytes,
      seq,
    };
    const detail: Record<string, unknown> = sourceJobId
      ? { source_job_id: sourceJobId, job_id: job.id }
      : { job_id: job.id };
    if (bulk) detail.bulk = true;
    appendEvent(
      doc.id,
      sourceJobId ? "job.reprocess_requested" : "document.reprocess_requested",
      detail,
      "user",
    );
    return job;
  }

  // ---- search helpers ----------------------------------------------------

  function currentIndex(): DemoSearchIndex {
    if (!cachedIndex || cachedIndexRevision !== revision) {
      cachedIndex = buildSearchIndex(state);
      cachedIndexRevision = revision;
    }
    return cachedIndex;
  }

  function keywordItems(query: string): SearchItem[] {
    const hits = keywordSearch(currentIndex(), query);
    const items: SearchItem[] = [];
    for (const hit of hits) {
      const doc = findDoc(hit.document_id);
      if (!doc) continue;
      items.push({
        document_id: hit.document_id,
        document: deepClone(doc),
        chunk_id: hit.chunk_id,
        chunk_index: hit.chunk_index,
        page_no: hit.page_no,
        snippet: makeSnippet(hit.text, query),
        score: hit.score,
        score_breakdown: { bm25: hit.score, vector: null, rrf: null, rerank: null },
      });
    }
    return items;
  }

  function presetItems(preset: SearchItem[], kind: "semantic" | "hybrid"): SearchItem[] {
    return preset.map((raw) => {
      const item = deepClone(raw);
      if (kind === "semantic") {
        return {
          ...item,
          score_breakdown: {
            bm25: null,
            vector: item.score_breakdown?.vector ?? item.score,
            rrf: null,
            rerank: null,
          },
        };
      }
      return {
        ...item,
        score_breakdown: {
          bm25: item.score_breakdown?.bm25 ?? null,
          vector: item.score_breakdown?.vector ?? null,
          rrf: item.score_breakdown?.rrf ?? item.score,
          rerank: null,
        },
      };
    });
  }

  function applyLive(items: SearchItem[], filters: FilterValues): SearchItem[] {
    const out: SearchItem[] = [];
    for (const item of items) {
      const doc = findDoc(item.document_id);
      if (!doc) continue;
      if (!matchesFilters(doc, findingsOf(doc.id), filters)) continue;
      out.push({ ...item, document: deepClone(doc) });
    }
    return out;
  }

  // ---- reconciliation helpers -------------------------------------------

  function knownBatchIds(): Set<string> {
    const known = new Set<string>(Object.values(state.batches));
    for (const doc of state.documents) if (doc.batch_id) known.add(doc.batch_id);
    return known;
  }

  function validateBatchId(batchId: string | null | undefined): string | null {
    if (batchId === null || batchId === undefined || batchId === "") return null;
    if (!knownBatchIds().has(batchId)) {
      throw errorOf(404, "BATCH_NOT_FOUND", "Batch not found");
    }
    return batchId;
  }

  function computeReconciliation(
    sourceDoc: DocumentSummary,
    targetDoc: DocumentSummary,
    sourceRecordIndex: number,
    targetRecordIndex: number,
    batchId: string | null,
    createdBy: string,
    stamp: string,
  ): ReconciliationOut {
    const sourceRecord = state.details[sourceDoc.id]?.records?.find(
      (record) => record.record_index === sourceRecordIndex,
    );
    const targetRecord = state.details[targetDoc.id]?.records?.find(
      (record) => record.record_index === targetRecordIndex,
    );
    if (!sourceRecord?.extraction || !targetRecord?.extraction) {
      throw errorOf(404, "RECORD_NOT_FOUND", "Document record or version not found");
    }
    const comparison = compareRecords(
      sourceRecord.extraction.data,
      targetRecord.extraction.data,
    );
    const effectiveBatch =
      batchId ??
      (sourceDoc.batch_id && sourceDoc.batch_id === targetDoc.batch_id
        ? sourceDoc.batch_id
        : null);
    state.reconciliations = state.reconciliations.filter(
      (row) =>
        !(
          row.source_document_id === sourceDoc.id &&
          row.source_record_index === sourceRecordIndex &&
          row.target_document_id === targetDoc.id &&
          row.target_record_index === targetRecordIndex
        ),
    );
    const row: ReconciliationOut = {
      id: `demo-rec-${state.counters.reconciliation++}`,
      batch_id: effectiveBatch,
      source_document_id: sourceDoc.id,
      target_document_id: targetDoc.id,
      source_record_index: sourceRecordIndex,
      target_record_index: targetRecordIndex,
      status: comparison.status,
      score: comparison.score,
      field_results: comparison.field_results,
      line_item_results: comparison.line_item_results,
      created_at: stamp,
      created_by: createdBy,
    };
    state.reconciliations.push(row);
    return row;
  }

  // ---- manual correction helpers ---------------------------------------

  function normalizePatchFields(raw: unknown): Record<string, unknown> {
    if (raw === null || raw === undefined) return {};
    if (typeof raw !== "object" || Array.isArray(raw)) {
      throw new ValidationError("fields", "must be an object");
    }
    const out: Record<string, unknown> = {};
    for (const [name, value] of Object.entries(raw as Record<string, unknown>)) {
      if (!MANUAL_SCALARS.has(name)) {
        throw new ValidationError(name, "field is not editable");
      }
      if (name === "document_type") {
        if (value === null || value === "") out[name] = null;
        else if (typeof value === "string" && DOCUMENT_TYPES.includes(value)) out[name] = value;
        else throw new ValidationError(name, `must be one of ${DOCUMENT_TYPES.join(", ")}`);
      } else if (name in MANUAL_TEXT_LIMITS) {
        let candidate: unknown = value;
        if (name === "invoice_number" && typeof candidate === "number" && Number.isFinite(candidate)) {
          candidate = String(candidate);
        }
        out[name] = normalizeOptionalText(candidate, name, MANUAL_TEXT_LIMITS[name]);
      } else if (MANUAL_DATES.has(name)) {
        if (value === null || value === "") out[name] = null;
        else {
          const parsed = normalizeIsoDate(value);
          if (!parsed) throw new ValidationError(name, "must be a valid date (YYYY-MM-DD)");
          out[name] = parsed;
        }
      } else if (name === "currency") {
        if (value === null || value === "") out[name] = null;
        else if (typeof value === "string" && /^[A-Za-z]{3}$/.test(value.trim())) {
          out[name] = value.trim().toUpperCase();
        } else {
          throw new ValidationError(name, "must be an ISO-4217 currency code");
        }
      } else if (MANUAL_MONEY.has(name)) {
        if (value === null || value === "") out[name] = null;
        else if (
          typeof value === "boolean" ||
          (typeof value !== "number" && typeof value !== "string")
        ) {
          throw new ValidationError(name, "must be a number or null");
        } else {
          const parsed = toNumber(value);
          if (parsed === null) throw new ValidationError(name, "must be a number or null");
          out[name] = roundTo(parsed, 2);
        }
      }
    }
    return out;
  }

  function lineItemsEqual(existing: unknown, incoming: LineItemPatch[]): boolean {
    if (!Array.isArray(existing) || existing.length !== incoming.length) return false;
    return incoming.every((item, index) => {
      const current = existing[index];
      if (typeof current !== "object" || current === null) return false;
      const row = current as Record<string, unknown>;
      return LINE_ITEM_KEYS.every((key) => {
        const left = row[key] ?? null;
        const right = (item as unknown as Record<string, unknown>)[key] ?? null;
        return left === right;
      });
    });
  }

  function applyManualEdits(
    current: Extraction,
    fields: Record<string, unknown>,
    lineItems: LineItemPatch[] | null,
  ): {
    data: InvoiceData;
    confidence: Record<string, number>;
    evidence: Record<string, EvidenceEntry[]>;
    lineItemConfidence: Array<Record<string, number>>;
    changed: string[];
  } {
    const data = deepClone(current.data) as unknown as Record<string, unknown>;
    const confidence: Record<string, number> = { ...(current.confidence ?? {}) };
    const evidence: Record<string, EvidenceEntry[]> = deepClone(current.evidence ?? {});
    const changed: string[] = [];

    for (const [name, value] of Object.entries(fields)) {
      if (data[name] !== value) {
        data[name] = value;
        changed.push(name);
        if (value === null) {
          confidence[name] = 0;
          delete evidence[name];
        } else {
          confidence[name] = 1;
          // Backend stores a minimal manual provenance marker.
          evidence[name] = [{ source: "manual" } as unknown as EvidenceEntry];
        }
      }
    }

    let lineItemConfidence: Array<Record<string, number>>;
    const existingItems = Array.isArray(data.line_items) ? data.line_items : [];
    if (lineItems !== null && !lineItemsEqual(existingItems, lineItems)) {
      data.line_items = deepClone(lineItems);
      changed.push("line_items");
      confidence.line_items = lineItems.length ? 1 : 0;
      lineItemConfidence = [];
      lineItems.forEach((item, index) => {
        const itemConfidence: Record<string, number> = {};
        for (const key of LINE_ITEM_KEYS) {
          const value = (item as unknown as Record<string, unknown>)[key];
          const present = value !== null && value !== undefined && value !== "";
          itemConfidence[key] = present ? 1 : 0;
          const evidenceKey = `line_items.${index}.${key}`;
          if (present) evidence[evidenceKey] = [{ source: "manual" } as unknown as EvidenceEntry];
          else delete evidence[evidenceKey];
        }
        lineItemConfidence.push(itemConfidence);
      });
    } else {
      lineItemConfidence = (current.line_item_confidence ?? []).map((row) => {
        const copy: Record<string, number> = {};
        for (const [key, value] of Object.entries(row)) {
          if (typeof value === "number") copy[key] = value;
        }
        return copy;
      });
    }

    const positives: number[] = [];
    for (const [key, value] of Object.entries(confidence)) {
      if (key !== "overall" && typeof value === "number" && value > 0) positives.push(value);
    }
    confidence.overall = positives.length
      ? roundTo(positives.reduce((sum, value) => sum + value, 0) / positives.length, 3)
      : 0;

    return {
      data: data as unknown as InvoiceData,
      confidence,
      evidence,
      lineItemConfidence,
      changed,
    };
  }

  // ---- export helpers ----------------------------------------------------

  // Mirrors backend `_spreadsheet_safe` (exports.py): probe the first
  // non-whitespace character for formula prefixes; a leading tab or CR is
  // always neutralized.
  function neutralizeFormula(value: string): string {
    if (!value) return value;
    const probe = value.replace(/^[ \t\r\n]+/, "");
    if (value[0] === "\t" || value[0] === "\r" || (probe && "=+-@".includes(probe[0]))) {
      return `'${value}`;
    }
    return value;
  }

  function csvCell(value: unknown, numeric = false): string {
    if (numeric) {
      if (typeof value === "number" && Number.isFinite(value)) return value.toFixed(2);
      return "";
    }
    const text = neutralizeFormula(value === null || value === undefined ? "" : String(value));
    return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  }

  function exportTimestamp(): string {
    return iso(clock()).replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
  }

  // ---- asset URLs --------------------------------------------------------

  function documentFileUrl(id: string): string {
    if (!findDoc(id)) return "";
    const relative = pristine.files?.[id];
    return relative ? joinAssetUrl(baseUrl, relative) : "";
  }

  function pageImageUrl(id: string, pageNo: number, _dpi?: number): string {
    if (!findDoc(id)) return "";
    const relative = pristine.page_images?.[id]?.[String(pageNo)];
    return relative ? joinAssetUrl(baseUrl, relative) : "";
  }

  // -------------------------------------------------------------------------
  // LedgerApi methods
  // -------------------------------------------------------------------------

  const api: LedgerApi = {
    async uploadDocuments(files, batchName, onProgress) {
      advanceAll();
      if (!files || files.length === 0) {
        throw errorOf(400, "NO_FILES", "At least one file is required");
      }
      const limits = pristine.system_info?.upload_limits;
      const maxFiles = limits?.max_files_per_request ?? 20;
      if (files.length > maxFiles) {
        throw errorOf(400, "TOO_MANY_FILES", `Maximum ${maxFiles} files per request`);
      }
      const batchLabel = (batchName ?? "").trim();
      if (batchLabel.length > 255) {
        throw fieldError("batch_name", "must be at most 255 characters");
      }
      const maxMb = limits?.max_upload_mb ?? 100;
      const maxBytes = maxMb * 1024 * 1024;
      const planned: Array<{ file: File; name: string; ext: string; size: number }> = [];
      for (const file of files) {
        const { name, ext } = sanitizeUploadName(file.name);
        if (!(ext in EXTENSION_MIME)) {
          throw errorOf(
            415,
            "UNSUPPORTED_TYPE",
            `Unsupported file type '${ext || "none"}' for '${name}' — supported: ${SUPPORTED_EXTENSIONS_TEXT}`,
          );
        }
        const size = Number(file.size) || 0;
        if (size === 0) throw errorOf(422, "EMPTY_FILE", `'${name}' is empty`);
        if (size > maxBytes) {
          throw errorOf(413, "FILE_TOO_LARGE", `'${name}' exceeds the ${maxMb} MB limit`);
        }
        planned.push({ file, name, ext, size });
      }
      onProgress?.(35);
      const nowMs = clock();
      const stamp = iso(nowMs);
      let batchId: string | null = null;
      if (batchLabel) {
        batchId = state.batches[batchLabel];
        if (!batchId) {
          batchId = `demo-batch-${state.counters.batch++}`;
          state.batches[batchLabel] = batchId;
        }
      }
      const created: DocumentSummary[] = [];
      const duplicates: DocumentSummary[] = [];
      for (const item of planned) {
        const fingerprint = `${item.name}|${item.size}|${Number(item.file.lastModified) || 0}`;
        const duplicateId = state.upload_keys[fingerprint];
        const existing = duplicateId ? findDoc(duplicateId) : undefined;
        if (existing) {
          duplicates.push({ ...deepClone(existing), duplicate_of: existing.id });
          continue;
        }
        const seq = state.counters.document++;
        const id = `demo-doc-${seq}`;
        const summary: DocumentSummary = {
          id,
          filename: item.name,
          original_filename: item.name,
          extension: item.ext,
          mime_type: EXTENSION_MIME[item.ext],
          size_bytes: item.size,
          page_count: null,
          sheet_count: null,
          batch_id: batchId,
          uploaded_by: "user",
          language: null,
          status: "queued",
          stage: "queued",
          progress: 0,
          doc_type: null,
          needs_review: false,
          review_status: "pending",
          has_text_layer: null,
          ocr_used: false,
          ocr_pages: null,
          quality_score: null,
          is_near_duplicate: false,
          duplicate_of: null,
          error_code: null,
          error_message: null,
          processing_ms: null,
          created_at: stamp,
          completed_at: null,
          invoice_number: null,
          supplier_name: null,
          invoice_date: null,
          currency: null,
          total: null,
        };
        setDocUpdatedAt(summary, stamp);
        state.upload_keys[fingerprint] = id;
        state.documents.push(summary);
        state.details[id] = {
          ...deepClone(summary),
          extraction: null,
          findings: [],
          records: [],
        };
        state.pages[id] = { document_id: id, pages: [] };
        state.texts[id] = { document_id: id, page_count: 0, char_count: 0, text: "", pages: [] };
        state.histories[id] = { document_id: id, versions: [], events: [], findings: [] };
        appendEvent(
          id,
          "document.uploaded",
          { filename: item.name, size_bytes: item.size, sha256: fingerprint },
          "user",
        );
        const job = createJob(id, "process", stamp);
        const failure = uploadFailureFor(item.name, item.ext);
        state.sims[id] = {
          document_id: id,
          job_id: job.id,
          kind: "process",
          started_at: nowMs,
          duration_ms: PROCESS_MS,
          outcome: failure ? "fail" : "complete",
          error_code: failure?.code ?? null,
          error_message: failure?.message ?? null,
          filename: item.name,
          extension: item.ext,
          size_bytes: item.size,
          seq,
        };
        created.push(deepClone(summary));
      }
      commit();
      onProgress?.(100);
      return { documents: created, duplicates };
    },

    async listDocuments(params?: DocumentListParams): Promise<DocumentList> {
      advanceAll();
      const p = params ?? {};
      const sort = (p.sort ?? "created_at") as string;
      if (!(SORT_KEYS as readonly string[]).includes(sort)) {
        throw fieldError("sort", `must be one of ${SORT_KEYS.join(", ")}`);
      }
      const order = (p.order ?? "desc") as string;
      if (order !== "asc" && order !== "desc") {
        throw fieldError("order", "must be 'asc' or 'desc'");
      }
      const { limit, offset } = pageBounds(p.limit, p.offset, 20, 100);
      const filtered = state.documents.filter((doc) =>
        matchesFilters(doc, findingsOf(doc.id), p as FilterValues),
      );
      filtered.sort((a, b) => {
        const cmp = compareSortValues(a, b, sort as SortKey, order);
        return cmp !== 0 ? cmp : compareIds(a.id, b.id, order);
      });
      return {
        items: deepClone(filtered.slice(offset, offset + limit)),
        total: filtered.length,
        limit,
        offset,
      };
    },

    async getDocument(id: string): Promise<DocumentDetail> {
      advanceAll();
      requireDoc(id);
      return docDetail(id);
    },

    async getDocumentStatus(id: string): Promise<StatusOut> {
      advanceAll();
      const doc = requireDoc(id);
      return {
        id: doc.id,
        status: doc.status,
        stage: doc.stage,
        progress: doc.progress,
        needs_review: doc.needs_review,
        review_status: doc.review_status,
        error_code: doc.error_code,
        error_message: doc.error_message,
        updated_at: docUpdatedAt(doc),
      };
    },

    async getDocumentPages(id: string): Promise<DocumentPagesOut> {
      advanceAll();
      requireDoc(id);
      return deepClone(state.pages[id] ?? { document_id: id, pages: [] });
    },

    async getDocumentText(id: string): Promise<DocumentTextOut> {
      advanceAll();
      requireDoc(id);
      return deepClone(
        state.texts[id] ?? {
          document_id: id,
          page_count: 0,
          char_count: 0,
          text: "",
          pages: [],
        },
      );
    },

    async getDocumentHistory(id: string): Promise<DocumentHistory> {
      advanceAll();
      requireDoc(id);
      const history = state.histories[id];
      return deepClone({
        document_id: id,
        versions: history?.versions ?? [],
        events: history?.events ?? [],
        findings: history?.findings ?? [],
      });
    },

    async patchExtraction(id: string, body: ExtractionPatch): Promise<DocumentDetail> {
      advanceAll();
      const doc = requireDoc(id);
      if (doc.status !== "completed") {
        throw errorOf(
          409,
          "WRONG_STATE",
          `Document is '${doc.status}'; only completed documents can be corrected`,
        );
      }
      const recordIndex = body.record_index ?? 0;
      if (!Number.isInteger(recordIndex) || recordIndex < 0) {
        throw fieldError("record_index", "must be a non-negative integer");
      }
      const detail = state.details[id];
      const record = detail?.records?.find((row) => row.record_index === recordIndex);
      if (!record) {
        throw errorOf(404, "RECORD_NOT_FOUND", `Record ${recordIndex} not found`);
      }
      if (!record.extraction) {
        throw errorOf(409, "WRONG_STATE", "Document has no current extraction version");
      }
      let fields: Record<string, unknown>;
      let lineItems: LineItemPatch[] | null = null;
      try {
        fields = normalizePatchFields(body.fields);
        if (body.line_items !== null && body.line_items !== undefined) {
          lineItems = normalizePatchLineItems(body.line_items);
        }
      } catch (err) {
        if (err instanceof ValidationError) {
          throw errorOf(422, "VALIDATION_ERROR", err.message, [
            { field: err.field, message: err.message },
          ]);
        }
        throw err;
      }
      const edited = applyManualEdits(record.extraction, fields, lineItems);
      if (edited.changed.length === 0) return docDetail(id);

      const history = ensureHistory(id);
      const maxVersion = Math.max(
        0,
        ...history.versions.map((row) => row.version),
        record.extraction.version,
      );
      const version = maxVersion + 1;
      const stamp = nowIso();
      const extraction: Extraction = {
        version,
        origin: "manual",
        provider: "manual",
        model: null,
        prompt_version: null,
        runtime_ms: null,
        raw_response_digest: null,
        data: edited.data,
        confidence: edited.confidence,
        evidence: edited.evidence,
        line_item_confidence: edited.lineItemConfidence,
        warnings: deepClone(record.extraction.warnings ?? []),
        created_at: stamp,
      };
      record.extraction = extraction;
      if (recordIndex === 0) detail.extraction = extraction;
      detail.extraction =
        detail.records.find((row) => row.record_index === 0)?.extraction ??
        detail.extraction ??
        extraction;
      appendVersion(id, extraction, "user");

      refreshSummary(id);
      if (edited.changed.includes("document_type")) {
        doc.doc_type = extraction.data.document_type
          ? String(extraction.data.document_type)
          : "unknown";
      }
      const drafts = buildDrafts(id, recordIndex, extraction.data, state.reconciliations);
      revalidateInternal(id);
      appendEvent(
        id,
        "extraction.updated",
        {
          record_index: recordIndex,
          version,
          changed_fields: edited.changed,
          reason: body.reason ?? null,
          findings: drafts.length,
          needs_review: doc.needs_review,
        },
        "user",
      );
      commit();
      return docDetail(id);
    },

    async revalidateDocument(id: string): Promise<RevalidateOut> {
      advanceAll();
      const doc = requireDoc(id);
      if (doc.status !== "completed") {
        throw errorOf(
          409,
          "WRONG_STATE",
          `Document is '${doc.status}'; only completed documents can be re-validated`,
        );
      }
      const stamp = nowIso();
      const result = runValidation(id, "user", stamp);
      commit();
      return {
        document_id: id,
        records: result.records,
        findings: result.findings,
        diff: result.diff,
        needs_review: result.needs_review,
        review_status: result.review_status,
        near_duplicate: result.near_duplicate,
      };
    },

    async reprocessDocument(id: string): Promise<ReprocessOut> {
      advanceAll();
      const doc = requireDoc(id);
      if (doc.status === "queued" || doc.status === "processing") {
        throw errorOf(409, "ALREADY_PROCESSING", `Document is already '${doc.status}'`);
      }
      const job = startReprocess(doc, null, false);
      commit();
      return { document_id: id, job_id: job.id, status: "queued" };
    },

    async approveDocument(id: string): Promise<ApproveOut> {
      advanceAll();
      const doc = requireDoc(id);
      if (doc.status !== "completed") {
        throw errorOf(
          409,
          "WRONG_STATE",
          `Document is '${doc.status}'; only completed documents can be approved`,
        );
      }
      const blocking = findingsOf(id).filter(isBlockingFinding);
      if (blocking.length > 0) {
        throw errorOf(
          409,
          "OPEN_FINDINGS",
          `Document has ${blocking.length} open blocking finding(s); resolve or ignore them first`,
          { open_blocking: blocking.length },
        );
      }
      if (doc.review_status !== "approved") {
        const previous = doc.review_status;
        doc.review_status = "approved";
        doc.needs_review = false;
        setDocUpdatedAt(doc, nowIso());
        syncDetailSummary(id);
        appendEvent(
          id,
          "document.approved",
          { previous, findings_open_blocking: 0 },
          "user",
        );
        commit();
      }
      return { document_id: id, review_status: doc.review_status, needs_review: doc.needs_review };
    },

    async resolveFinding(
      docId: string,
      findingId: number,
      body: FindingResolveIn,
    ): Promise<FindingOut> {
      advanceAll();
      const doc = requireDoc(docId);
      const findings = findingsOf(docId);
      const finding = findings.find((row) => row.id === findingId);
      if (!finding) throw errorOf(404, "NOT_FOUND", "Finding not found");
      if (finding.status !== "open") {
        throw errorOf(409, "FINDING_NOT_OPEN", `Finding is already '${finding.status}'`);
      }
      const note = (body.note ?? "").trim();
      if (!note) {
        throw errorOf(422, "VALIDATION_ERROR", "A resolution note is required", [
          { field: "note", message: "must not be empty" },
        ]);
      }
      const stamp = nowIso();
      finding.status = body.action === "resolve" ? "resolved" : "ignored";
      finding.resolution_note = note.slice(0, 500);
      finding.resolved_by = "user";
      finding.resolved_at = stamp;
      finding.updated_at = stamp;
      applyReviewState(docId);
      appendEvent(
        docId,
        body.action === "resolve" ? "finding.resolved" : "finding.ignored",
        {
          finding_id: finding.id,
          rule_code: finding.rule_code,
          field: finding.field,
          note: finding.resolution_note,
          needs_review: doc.needs_review,
        },
        "user",
      );
      setFindings(docId, findings);
      commit();
      return deepClone(finding);
    },

    async deleteDocument(id: string): Promise<void> {
      advanceAll();
      const doc = requireDoc(id);
      if (doc.status === "queued" || doc.status === "processing") {
        throw errorOf(
          409,
          "WRONG_STATE",
          `Document is '${doc.status}'; only completed or failed documents can be deleted`,
        );
      }
      state.documents = state.documents.filter((row) => row.id !== id);
      delete state.details[id];
      delete state.pages[id];
      delete state.texts[id];
      delete state.histories[id];
      delete state.sims[id];
      state.chunks = state.chunks.filter((chunk) => chunk.document_id !== id);
      state.jobs = state.jobs.filter((job) => job.document_id !== id);
      state.reconciliations = state.reconciliations.filter(
        (row) => row.source_document_id !== id && row.target_document_id !== id,
      );
      for (const key of Object.keys(state.upload_keys)) {
        if (state.upload_keys[key] === id) delete state.upload_keys[key];
      }
      for (const other of state.documents) {
        if (other.duplicate_of === id) other.duplicate_of = null;
      }
      commit();
    },

    async searchDocuments(params: SearchParams): Promise<SearchResponse> {
      advanceAll();
      const started = typeof performance !== "undefined" ? performance.now() : Date.now();
      const q = params.q ?? "";
      if (!q.trim()) {
        throw errorOf(422, "VALIDATION_ERROR", "Search query is required", [
          { field: "q", message: "must not be empty" },
        ]);
      }
      if (q.length > 500) {
        throw fieldError("q", "must be at most 500 characters");
      }
      const mode = params.mode ?? "hybrid";
      if (mode !== "keyword" && mode !== "semantic" && mode !== "hybrid") {
        throw fieldError("mode", "must be one of keyword, semantic, hybrid");
      }
      const cursorOffset = decodeDemoCursor(params.cursor);
      if (cursorOffset === null) {
        throw errorOf(422, "INVALID_CURSOR", "The search cursor is invalid");
      }
      const { limit } = pageBounds(params.limit, 0, DEFAULT_SEARCH_LIMIT, MAX_SEARCH_LIMIT);
      const norm = normalizeQuery(q);
      const filters = params as FilterValues;
      let ranked: SearchItem[];
      let degraded = false;

      if (mode === "keyword") {
        ranked = applyLive(keywordItems(q), filters);
      } else if (mode === "semantic") {
        const preset = pristine.search_presets?.semantic?.[norm];
        if (preset) {
          ranked = applyLive(presetItems(preset, "semantic"), filters);
        } else {
          degraded = true;
          ranked = applyLive(keywordItems(q), filters);
        }
      } else {
        const hybridPreset = pristine.search_presets?.hybrid?.[norm];
        if (hybridPreset) {
          ranked = applyLive(presetItems(hybridPreset, "hybrid"), filters);
        } else {
          const kwFiltered = applyLive(keywordItems(q), filters);
          const semanticPreset = pristine.search_presets?.semantic?.[norm];
          let semFiltered: SearchItem[];
          if (semanticPreset) {
            semFiltered = applyLive(presetItems(semanticPreset, "semantic"), filters);
          } else {
            degraded = true;
            semFiltered = kwFiltered.map((item) => ({
              ...item,
              score_breakdown: { bm25: null, vector: null, rrf: null, rerank: null },
            }));
          }
          const kwLeg = kwFiltered.map((item) => ({
            key: `${item.document_id}:${item.chunk_id}`,
            score: item.score,
            item,
          }));
          const semLeg = semFiltered.map((item) => ({
            key: `${item.document_id}:${item.chunk_id}`,
            score: item.score,
            vector: semanticPreset ? (item.score_breakdown.vector ?? item.score) : null,
            item,
          }));
          const kwByKey = new Map(kwLeg.map((hit) => [hit.key, hit.item]));
          const semByKey = new Map(semLeg.map((hit) => [hit.key, hit.item]));
          const fused = rrfFuse(
            kwLeg.map((hit) => ({ key: hit.key, score: hit.score })),
            semLeg.map((hit) => ({ key: hit.key, score: hit.score, vector: hit.vector })),
          );
          ranked = fused.map((entry) => {
            const base = kwByKey.get(entry.key) ?? semByKey.get(entry.key);
            const item = base as SearchItem;
            return {
              ...item,
              score: entry.rrf,
              score_breakdown: {
                bm25: entry.bm25,
                vector: entry.vector,
                rrf: entry.rrf,
                rerank: null,
              },
            };
          });
        }
      }

      if (params.rerank === true) degraded = true;
      const total = ranked.length;
      const page = ranked.slice(cursorOffset, cursorOffset + limit);
      const nextOffset = cursorOffset + page.length;
      const next_cursor =
        page.length > 0 && nextOffset < total ? encodeDemoCursor(nextOffset) : null;
      const ended = typeof performance !== "undefined" ? performance.now() : Date.now();
      const took_ms = Math.max(0, Math.round((ended - started) * 100) / 100);
      return {
        q,
        mode,
        items: page,
        total,
        limit,
        next_cursor,
        took_ms,
        reranked: false,
        degraded,
        lexical_backend: "minisearch",
      };
    },

    async listReconciliations(
      params?: ReconciliationListParams,
    ): Promise<ReconciliationList> {
      advanceAll();
      const p = params ?? {};
      const { limit, offset } = pageBounds(p.limit, p.offset, 20, 100);
      const filtered = state.reconciliations.filter((row) => {
        if (
          p.document_id &&
          row.source_document_id !== p.document_id &&
          row.target_document_id !== p.document_id
        ) {
          return false;
        }
        if (p.status && row.status !== p.status) return false;
        if (p.batch_id && row.batch_id !== p.batch_id) return false;
        return true;
      });
      filtered.sort((a, b) => {
        const left = a.created_at;
        const right = b.created_at;
        if (left !== right) return left < right ? 1 : -1;
        return compareIds(a.id, b.id, "desc");
      });
      return {
        items: deepClone(filtered.slice(offset, offset + limit)),
        total: filtered.length,
        limit,
        offset,
      };
    },

    async createReconciliation(body: ReconciliationIn): Promise<ReconciliationOut> {
      advanceAll();
      const sourceRecordIndex = body.source_record_index ?? 0;
      const targetRecordIndex = body.target_record_index ?? 0;
      if (
        body.source_document_id === body.target_document_id &&
        sourceRecordIndex === targetRecordIndex
      ) {
        throw errorOf(422, "SAME_DOCUMENT", "Source and target records must differ");
      }
      const sourceDoc = findDoc(body.source_document_id);
      if (!sourceDoc) throw errorOf(404, "NOT_FOUND", "Source document not found");
      if (sourceDoc.status !== "completed") {
        throw errorOf(
          409,
          "WRONG_STATE",
          `Source document is '${sourceDoc.status}'; only completed documents can be reconciled`,
        );
      }
      const targetDoc = findDoc(body.target_document_id);
      if (!targetDoc) throw errorOf(404, "NOT_FOUND", "Target document not found");
      if (targetDoc.status !== "completed") {
        throw errorOf(
          409,
          "WRONG_STATE",
          `Target document is '${targetDoc.status}'; only completed documents can be reconciled`,
        );
      }
      const batchId = validateBatchId(body.batch_id ?? null);
      const stamp = nowIso();
      const row = computeReconciliation(
        sourceDoc,
        targetDoc,
        sourceRecordIndex,
        targetRecordIndex,
        batchId,
        "user",
        stamp,
      );
      runValidation(sourceDoc.id, "user", stamp);
      commit();
      return deepClone(row);
    },

    async autoReconcile(body?: AutoReconcileIn): Promise<AutoReconcileOut> {
      advanceAll();
      const batchId = validateBatchId(body?.batch_id ?? null);
      const docs = state.documents
        .filter((doc) => doc.status === "completed" && (batchId === null || doc.batch_id === batchId))
        .slice()
        .sort((a, b) => {
          if (a.created_at !== b.created_at) return a.created_at < b.created_at ? -1 : 1;
          return compareIds(a.id, b.id, "asc");
        });
      const sources = docs.filter(isSpreadsheetDoc);
      const targets: Array<{ doc: DocumentSummary; record: RecordOut; extraction: Extraction }> = [];
      for (const doc of docs) {
        if (isSpreadsheetDoc(doc)) continue;
        const records = (state.details[doc.id]?.records ?? [])
          .filter((record): record is RecordOut & { extraction: Extraction } =>
            Boolean(record.extraction),
          )
          .sort((a, b) => a.record_index - b.record_index);
        for (const record of records) targets.push({ doc, record, extraction: record.extraction });
      }
      const matches: Array<{
        sourceDoc: DocumentSummary;
        targetDoc: DocumentSummary;
        sourceRecordIndex: number;
        targetRecordIndex: number;
      }> = [];
      for (const sourceDoc of sources) {
        const sourceRecords = (state.details[sourceDoc.id]?.records ?? [])
          .filter((record): record is RecordOut & { extraction: Extraction } =>
            Boolean(record.extraction),
          )
          .sort((a, b) => a.record_index - b.record_index);
        for (const sourceRecord of sourceRecords) {
          let best: { doc: DocumentSummary; recordIndex: number; score: number } | null = null;
          for (const target of targets) {
            if (target.doc.id === sourceDoc.id) continue;
            const result = reconciliationMatchScore(
              sourceRecord.extraction.data,
              target.extraction.data,
            );
            if (result.ok && (best === null || result.score > best.score)) {
              best = {
                doc: target.doc,
                recordIndex: target.record.record_index,
                score: result.score,
              };
            }
          }
          if (best) {
            matches.push({
              sourceDoc,
              targetDoc: best.doc,
              sourceRecordIndex: sourceRecord.record_index,
              targetRecordIndex: best.recordIndex,
            });
          }
        }
      }
      const stamp = nowIso();
      const createdRows: ReconciliationOut[] = [];
      const sourcesToValidate = new Set<string>();
      for (const match of matches) {
        const row = computeReconciliation(
          match.sourceDoc,
          match.targetDoc,
          match.sourceRecordIndex,
          match.targetRecordIndex,
          batchId,
          "auto",
          stamp,
        );
        createdRows.push(row);
        sourcesToValidate.add(match.sourceDoc.id);
      }
      for (const docId of Array.from(sourcesToValidate).sort()) {
        runValidation(docId, "user", stamp);
      }
      commit();
      return {
        created: createdRows.length,
        reconciliation_ids: createdRows.map((row) => row.id),
        reconciliations: deepClone(createdRows),
      };
    },

    async exportDocuments(body: ExportIn): Promise<DownloadResult> {
      advanceAll();
      const filters = body as FilterValues;
      const docs = state.documents
        .filter((doc) => matchesFilters(doc, findingsOf(doc.id), filters))
        .slice()
        .sort((a, b) => {
          if (a.created_at !== b.created_at) return a.created_at < b.created_at ? -1 : 1;
          return compareIds(a.id, b.id, "asc");
        });
      if (body.format === "xlsx") {
        throw new Error(
          "XLSX export is available in the live stack. Use CSV or JSON in the demo.",
        );
      }
      const stamp = nowIso();
      if (body.format === "json") {
        const payload = {
          exported_at: stamp,
          count: docs.length,
          documents: docs.map((doc) => ({
            summary: deepClone(doc),
            extraction: deepClone(extractionOf(doc.id)),
            findings: deepClone(findingsOf(doc.id)),
          })),
        };
        return {
          blob: new Blob([JSON.stringify(payload, null, 2)], {
            type: "application/json;charset=utf-8",
          }),
          filename: `ledgerlens-export-${exportTimestamp()}.json`,
        };
      }
      if (body.format !== "csv") {
        throw fieldError("format", "must be one of csv, xlsx, json");
      }
      const header = [
        "filename",
        "status",
        "doc_type",
        "supplier",
        "invoice_number",
        "invoice_date",
        "currency",
        "subtotal",
        "tax",
        "total",
        "needs_review",
        "review_status",
        "findings_open",
        "created_at",
      ];
      const lines: string[] = [header.join(",")];
      for (const doc of docs) {
        const data = extractionOf(doc.id)?.data;
        const openFindings = findingsOf(doc.id).filter((f) => f.status === "open").length;
        lines.push(
          [
            csvCell(doc.filename),
            csvCell(doc.status),
            csvCell(doc.doc_type ?? ""),
            csvCell(data?.supplier_name ?? doc.supplier_name ?? ""),
            csvCell(data?.invoice_number ?? doc.invoice_number ?? ""),
            csvCell(data?.invoice_date ?? doc.invoice_date ?? ""),
            csvCell(data?.currency ?? doc.currency ?? ""),
            csvCell(toNumber(data?.subtotal), true),
            csvCell(toNumber(data?.tax), true),
            csvCell(toNumber(data?.total), true),
            csvCell(doc.needs_review ? "true" : "false"),
            csvCell(doc.review_status),
            String(openFindings),
            csvCell(doc.created_at),
          ].join(","),
        );
      }
      return {
        blob: new Blob([`${lines.join("\n")}\n`], { type: "text/csv;charset=utf-8" }),
        filename: `ledgerlens-export-${exportTimestamp()}.csv`,
      };
    },

    async getStatsOverview(): Promise<StatsOverview> {
      advanceAll();
      const countBy = (values: Array<string | null | undefined>): Record<string, number> => {
        const out: Record<string, number> = {};
        for (const value of values) {
          const key = value === null || value === undefined || value === "" ? "unknown" : String(value);
          out[key] = (out[key] ?? 0) + 1;
        }
        return out;
      };
      let totalPages = 0;
      let ocrPages = 0;
      let findingsOpen = 0;
      const findingsByRule: Record<string, number> = {};
      const findingsBySeverity: Record<string, number> = {};
      const supplierAgg = new Map<string, { documents: number; total: number }>();
      for (const doc of state.documents) {
        totalPages += state.pages[doc.id]?.pages?.length ?? 0;
        ocrPages += doc.ocr_pages ?? 0;
        for (const finding of findingsOf(doc.id)) {
          if (finding.status !== "open") continue;
          findingsOpen += 1;
          findingsByRule[finding.rule_code] = (findingsByRule[finding.rule_code] ?? 0) + 1;
          findingsBySeverity[finding.severity] = (findingsBySeverity[finding.severity] ?? 0) + 1;
        }
        if (doc.supplier_name !== null && doc.supplier_name !== undefined) {
          const entry = supplierAgg.get(doc.supplier_name) ?? { documents: 0, total: 0 };
          entry.documents += 1;
          entry.total += doc.total ?? 0;
          supplierAgg.set(doc.supplier_name, entry);
        }
      }
      const jobsByStatus: Record<string, number> = {};
      for (const job of state.jobs) jobsByStatus[job.status] = (jobsByStatus[job.status] ?? 0) + 1;
      const queueDepth = (jobsByStatus.queued ?? 0) + (jobsByStatus.running ?? 0);
      const processingTimes = state.documents
        .map((doc) => doc.processing_ms)
        .filter((value): value is number => typeof value === "number" && Number.isFinite(value))
        .sort((a, b) => a - b);
      const topSuppliers = Array.from(supplierAgg.entries())
        .map(([supplier, agg]) => ({
          supplier,
          documents: agg.documents,
          total: roundTo(agg.total, 2),
        }))
        .sort((a, b) =>
          b.documents !== a.documents
            ? b.documents - a.documents
            : a.supplier < b.supplier
              ? -1
              : a.supplier > b.supplier
                ? 1
                : 0,
        )
        .slice(0, 5);
      return {
        total_documents: state.documents.length,
        by_status: countBy(state.documents.map((doc) => doc.status)),
        by_type: countBy(state.documents.map((doc) => doc.doc_type)),
        by_review_status: countBy(state.documents.map((doc) => doc.review_status)),
        needs_review: state.documents.filter((doc) => doc.needs_review).length,
        total_pages: totalPages,
        ocr_pages: ocrPages,
        queue_depth: queueDepth,
        jobs: jobsByStatus,
        processing_p50_ms: percentile(processingTimes, 0.5),
        processing_p95_ms: percentile(processingTimes, 0.95),
        processing_count: processingTimes.length,
        findings_open: findingsOpen,
        findings_by_rule: findingsByRule,
        findings_by_severity: findingsBySeverity,
        top_suppliers: topSuppliers,
        daily_volume: deepClone(pristine.stats_timeseries?.points ?? []),
        generated_at: nowIso(),
      };
    },

    async getStatsTimeseries(days = 30): Promise<StatsTimeseries> {
      advanceAll();
      const all = pristine.stats_timeseries?.points ?? [];
      const requested = Number.isFinite(days) ? Math.floor(days) : 30;
      const count = Math.min(all.length, Math.max(1, requested));
      return {
        days: count,
        points: deepClone(all.slice(all.length - count)),
        generated_at: nowIso(),
      };
    },

    async listJobs(params?: JobListParams): Promise<JobList> {
      advanceAll();
      const p = params ?? {};
      const { limit, offset } = pageBounds(p.limit, p.offset, 50, 100);
      const filtered = state.jobs.filter((job) => {
        if (p.status && job.status !== p.status) return false;
        if (p.type && job.type !== p.type) return false;
        if (p.document_id && job.document_id !== p.document_id) return false;
        if (p.queue && job.queue !== p.queue) return false;
        return true;
      });
      filtered.sort((a, b) => {
        if (a.queued_at !== b.queued_at) return a.queued_at < b.queued_at ? 1 : -1;
        return compareIds(a.id, b.id, "desc");
      });
      return {
        items: deepClone(filtered.slice(offset, offset + limit)),
        total: filtered.length,
        limit,
        offset,
      };
    },

    async getJob(id: string): Promise<JobOut> {
      advanceAll();
      const job = state.jobs.find((row) => row.id === id);
      if (!job) throw errorOf(404, "NOT_FOUND", "Job not found");
      return deepClone(job);
    },

    async reprocessJob(id: string): Promise<JobReprocessOut> {
      advanceAll();
      const job = state.jobs.find((row) => row.id === id);
      if (!job) throw errorOf(404, "NOT_FOUND", "Job not found");
      if (job.status !== "failed") {
        throw errorOf(
          409,
          "JOB_NOT_FAILED",
          `Job is '${job.status}'; only failed jobs can be reprocessed`,
        );
      }
      const doc = findDoc(job.document_id);
      if (!doc) throw errorOf(404, "NOT_FOUND", "Document not found");
      if (doc.status === "queued" || doc.status === "processing") {
        throw errorOf(409, "ALREADY_PROCESSING", `Document is already '${doc.status}'`);
      }
      const newJob = startReprocess(doc, job.id, false);
      commit();
      return {
        source_job_id: job.id,
        job_id: newJob.id,
        document_id: doc.id,
        status: "queued",
      };
    },

    async reprocessFailedJobs(): Promise<ReprocessFailedOut> {
      advanceAll();
      const docIds = new Set<string>();
      for (const job of state.jobs) {
        if (job.status !== "failed") continue;
        const doc = findDoc(job.document_id);
        if (doc && doc.status === "failed") docIds.add(doc.id);
      }
      const ordered = Array.from(docIds).sort();
      const queued: JobReprocessOut[] = [];
      for (const docId of ordered) {
        const doc = findDoc(docId);
        if (!doc) continue;
        const failedJobs = state.jobs
          .filter((job) => job.document_id === docId && job.status === "failed")
          .slice()
          .sort((a, b) => {
            if (a.queued_at !== b.queued_at) return a.queued_at < b.queued_at ? 1 : -1;
            return compareIds(a.id, b.id, "desc");
          });
        const sourceJob = failedJobs[0];
        if (!sourceJob) continue;
        if (doc.status === "queued" || doc.status === "processing") continue;
        const newJob = startReprocess(doc, sourceJob.id, true);
        queued.push({
          source_job_id: sourceJob.id,
          job_id: newJob.id,
          document_id: docId,
          status: "queued",
        });
      }
      commit();
      return { requeued: queued.length, jobs: queued };
    },

    async getSystemInfo(): Promise<SystemInfo> {
      advanceAll();
      const info = deepClone(pristine.system_info);
      return {
        ...info,
        environment: "demo-snapshot",
        auth: { enabled: false, note: "Offline demo snapshot — sign-in is local only" },
      };
    },

    async health(): Promise<HealthOut> {
      return { status: "ok", service: "ledgerlens", version: pristine.system_info.version };
    },

    async ready(): Promise<ReadyOut> {
      return { status: "ready", checks: { database: true } };
    },

    documentFileUrl,

    pageImageUrl,

    async resolveAsset(url: string): Promise<string> {
      return url;
    },

    async listTokens() {
      return { tokens: [] };
    },

    async createToken() {
      throw errorOf(400, "DEMO_UNSUPPORTED", "API tokens are available in the live local service only.");
    },

    async revokeToken() {
      throw errorOf(400, "DEMO_UNSUPPORTED", "API tokens are available in the live local service only.");
    },

    async getLlmProviderSettings(): Promise<LlmProviderSettings> {
      const info = pristine.system_info;
      const llm = info.llm;
      const endpointHost = llm?.endpoint_host ?? "127.0.0.1";
      const model = llm?.model ?? info.llm_model ?? "qwen3-4b-instruct-2507";
      const apiStyle = llm?.api_style ?? "chat_completions";
      return {
        source: "env",
        base_url: `http://${endpointHost}:8081/v1`,
        model,
        api_style: apiStyle,
        endpoint_host: endpointHost,
        api_key_set: false,
        api_key_hint: null,
        extra_headers_keys: [],
        session_id_set: false,
        encryption_configured: false,
      };
    },

    async updateLlmProviderSettings(): Promise<LlmProviderSettings> {
      return api.getLlmProviderSettings();
    },

    async deleteLlmProviderSettings(): Promise<void> {
      return;
    },

    async testLlmProviderSettings(): Promise<LlmProviderTestResult> {
      return { ok: false, error: "unavailable_in_demo", latency_ms: 0 };
    },

    async resetDemo(): Promise<void> {
      if (storage) {
        try {
          storage.removeItem(DEMO_STATE_KEY);
        } catch {
          // ignore storage errors
        }
      }
      state = stateFromSnapshot(pristine);
      cachedIndex = null;
      cachedIndexRevision = -1;
      revision += 1;
    },
  };

  return api;
}

