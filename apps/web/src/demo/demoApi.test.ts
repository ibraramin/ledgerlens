import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../lib/api-error";
import { APP_BASE } from "../data/mode";
import type {
  DocumentDetail,
  DocumentHistory,
  DocumentSummary,
  Extraction,
  Finding,
  InvoiceData,
  JobOut,
  ReconciliationOut,
  SearchItem,
  SystemInfo,
  TimeseriesPoint,
} from "../types";
import { createDemoApiFromSnapshot } from "./api";
import { DEMO_STATE_KEY, type DemoSnapshot } from "./snapshot";

// ---------------------------------------------------------------------------
// Fixture: 3 documents (needs-review invoice, clean spreadsheet, failed PDF),
// 1 reconciliation, jobs, search chunks + semantic/hybrid presets.
// ---------------------------------------------------------------------------

const T0 = "2026-04-01T10:00:00.000Z";

function summary(partial: Partial<DocumentSummary> & { id: string }): DocumentSummary {
  return {
    filename: `${partial.id}.pdf`,
    original_filename: `${partial.id}.pdf`,
    extension: ".pdf",
    mime_type: "application/pdf",
    size_bytes: 1024,
    page_count: 1,
    sheet_count: null,
    batch_id: null,
    uploaded_by: "user",
    language: "en",
    status: "completed",
    stage: "done",
    progress: 100,
    doc_type: "invoice",
    needs_review: false,
    review_status: "auto_approved",
    has_text_layer: true,
    ocr_used: false,
    ocr_pages: 0,
    quality_score: null,
    is_near_duplicate: false,
    duplicate_of: null,
    error_code: null,
    error_message: null,
    processing_ms: 1000,
    created_at: T0,
    completed_at: T0,
    invoice_number: null,
    supplier_name: null,
    invoice_date: null,
    currency: null,
    total: null,
    ...partial,
  };
}

function extractionOf(version: number, data: InvoiceData, createdAt: string): Extraction {
  return {
    version,
    origin: "extracted",
    provider: "deterministic",
    model: null,
    prompt_version: null,
    runtime_ms: null,
    raw_response_digest: null,
    data,
    confidence: { overall: 0.95, invoice_number: 0.95, total: 0.95 },
    evidence: {},
    line_item_confidence: null,
    warnings: [],
    created_at: createdAt,
  };
}

const invData: InvoiceData = {
  document_type: "invoice",
  invoice_number: "INV-1001",
  invoice_date: "2026-04-01",
  due_date: null,
  supplier_name: "Acme Supplies Ltd",
  customer_name: "Globex Corp",
  supplier_address: null,
  customer_address: null,
  supplier_tax_id: null,
  customer_tax_id: null,
  currency: "USD",
  subtotal: 100,
  tax: 20,
  total: 150, // subtotal + tax = 120 -> TOTAL_MISMATCH
  line_items: [
    { line_no: 1, description: "Widget A", quantity: 1, unit_price: 100, tax_rate: 20, amount: 100 },
  ],
};
const sheetData: InvoiceData = {
  document_type: "spreadsheet_invoice",
  invoice_number: "INV-2002",
  invoice_date: "2026-04-02",
  due_date: null,
  supplier_name: "Beta Office Furnishings",
  customer_name: "Globex Corp",
  supplier_address: null,
  customer_address: null,
  supplier_tax_id: null,
  customer_tax_id: null,
  currency: "USD",
  subtotal: 200,
  tax: 20,
  total: 220,
  line_items: [
    { line_no: 1, description: "Office chair", quantity: 2, unit_price: 100, tax_rate: 10, amount: 200 },
  ],
};

const invSummary = summary({
  id: "inv-1",
  filename: "inv-1.pdf",
  original_filename: "inv-1.pdf",
  needs_review: true,
  review_status: "pending",
  doc_type: "invoice",
  processing_ms: 1200,
  created_at: "2026-04-01T10:00:00.000Z",
  completed_at: "2026-04-01T10:00:01.200Z",
  invoice_number: "INV-1001",
  supplier_name: "Acme Supplies Ltd",
  invoice_date: "2026-04-01",
  currency: "USD",
  total: 150,
});
const sheetSummary = summary({
  id: "sheet-1",
  filename: "sheet-1.csv",
  original_filename: "sheet-1.csv",
  extension: ".csv",
  mime_type: "text/csv",
  page_count: null,
  sheet_count: 1,
  doc_type: "spreadsheet_invoice",
  needs_review: false,
  review_status: "auto_approved",
  has_text_layer: true,
  processing_ms: 1400,
  created_at: "2026-04-02T10:00:00.000Z",
  completed_at: "2026-04-02T10:00:01.400Z",
  invoice_number: "INV-2002",
  supplier_name: "Beta Office Furnishings",
  invoice_date: "2026-04-02",
  currency: "USD",
  total: 220,
});
const failedSummary = summary({
  id: "fail-1",
  filename: "broken-scan.pdf",
  original_filename: "broken-scan.pdf",
  status: "failed",
  stage: "failed",
  progress: 0,
  page_count: null,
  doc_type: null,
  needs_review: false,
  review_status: "pending",
  has_text_layer: null,
  processing_ms: 800,
  created_at: "2026-04-03T10:00:00.000Z",
  completed_at: null,
  error_code: "UNREADABLE_PDF",
  error_message: "The PDF could not be read.",
});

const totalFinding: Finding = {
  id: 101,
  rule_code: "TOTAL_MISMATCH",
  severity: "error",
  field: "total",
  message: "total (150.00) does not equal subtotal + tax (120.00)",
  expected: "120.00",
  actual: "150.00",
  status: "open",
  record_index: 0,
  blocks_auto_approval: true,
  resolution_note: null,
  resolved_by: null,
  resolved_at: null,
  extraction_version: 1,
  detail: { subtotal: "100.00", tax: "20.00", total: "150.00" },
  created_at: T0,
  updated_at: T0,
};

const recInitial: ReconciliationOut = {
  id: "rec-1",
  batch_id: null,
  source_document_id: "sheet-1",
  target_document_id: "inv-1",
  source_record_index: 0,
  target_record_index: 0,
  status: "partial",
  score: 0.5,
  field_results: [
    {
      field: "total",
      source_value: "220.00",
      target_value: "150.00",
      status: "mismatch",
      method: "tolerance",
    },
  ],
  line_item_results: {
    status: "mismatched",
    source_count: 1,
    target_count: 1,
    matched_count: 0,
    mismatched_count: 0,
    pairs: [],
    unmatched_source: [{ line_no: 1, description: "Office chair" }],
    unmatched_target: [{ line_no: 1, description: "Widget A" }],
  },
  created_at: "2026-04-02T10:05:00.000Z",
  created_by: "user",
};

const jobInv: JobOut = {
  id: "j-inv",
  document_id: "inv-1",
  type: "process",
  status: "succeeded",
  attempt: 1,
  max_attempts: 3,
  queue: "doc",
  worker: "worker-1",
  error_code: null,
  error_message: null,
  queued_at: "2026-04-01T10:00:00.000Z",
  started_at: "2026-04-01T10:00:00.400Z",
  finished_at: "2026-04-01T10:00:01.200Z",
};
const jobSheet: JobOut = {
  ...jobInv,
  id: "j-sheet",
  document_id: "sheet-1",
  queued_at: "2026-04-02T10:00:00.000Z",
  started_at: "2026-04-02T10:00:00.400Z",
  finished_at: "2026-04-02T10:00:01.400Z",
};
const jobFailed: JobOut = {
  id: "j-fail",
  document_id: "fail-1",
  type: "process",
  status: "failed",
  attempt: 1,
  max_attempts: 3,
  queue: "doc",
  worker: "worker-1",
  error_code: "UNREADABLE_PDF",
  error_message: "The PDF could not be read.",
  queued_at: "2026-04-03T10:00:00.000Z",
  started_at: "2026-04-03T10:00:00.400Z",
  finished_at: "2026-04-03T10:00:00.800Z",
};

const points: TimeseriesPoint[] = Array.from({ length: 14 }, (_, index) => ({
  date: `2026-04-${String(index + 1).padStart(2, "0")}`,
  documents: 0,
  completed: 0,
  failed: 0,
  pages: 0,
  findings_created: 0,
}));

const systemInfo: SystemInfo = {
  version: "0.5.0-demo",
  environment: "test",
  extraction_mode: "never",
  llm_model: "qwen3-4b-instruct-2507",
  embeddings: { provider: "hash", model: "hash-256", dim: 256 },
  reranker: { provider: "lexical", model: "lexical" },
  search_limits: { default_limit: 20, max_limit: 100, candidate_limit: 500, rrf_k: 60, rerank_top_k: 25 },
  validation_thresholds: { abs_tol: 0.02, rel_tol: 0.001, low_confidence: 0.7, low_ocr_quality: 0.6, low_ocr_mean_conf: 0.6 },
  upload_limits: { max_upload_mb: 100, max_files_per_request: 20, max_pdf_pages: 200 },
  render_limits: { max_image_pixels: 80_000_000, ocr_render_dpi: 150, ocr_max_render_pixels: 20_000_000, page_image_default_dpi: 150, page_image_max_dpi: 200 },
  auth: { enabled: false, note: "test" },
};

function searchItem(
  document: DocumentSummary,
  chunkId: number,
  score: number,
  breakdown: SearchItem["score_breakdown"],
  snippet: string,
): SearchItem {
  return {
    document_id: document.id,
    document,
    chunk_id: chunkId,
    chunk_index: 0,
    page_no: 1,
    snippet,
    score,
    score_breakdown: breakdown,
  };
}

function makeSnapshot(): DemoSnapshot {
  const invExtraction = extractionOf(1, invData, T0);
  const sheetExtraction = extractionOf(1, sheetData, "2026-04-02T10:00:00.000Z");
  const invDetail: DocumentDetail = {
    ...invSummary,
    extraction: invExtraction,
    findings: [totalFinding],
    records: [{ record_index: 0, extraction: invExtraction, findings: [totalFinding] }],
  };
  const sheetDetail: DocumentDetail = {
    ...sheetSummary,
    extraction: sheetExtraction,
    findings: [],
    records: [{ record_index: 0, extraction: sheetExtraction, findings: [] }],
  };
  const failedDetail: DocumentDetail = {
    ...failedSummary,
    extraction: null,
    findings: [],
    records: [],
  };
  const invHistory: DocumentHistory = {
    document_id: "inv-1",
    versions: [
      {
        version: 1,
        origin: "extracted",
        provider: "deterministic",
        model: null,
        prompt_version: null,
        runtime_ms: null,
        raw_response_digest: null,
        is_current: true,
        created_at: T0,
        created_by: "system",
        data: invData as unknown as Record<string, unknown>,
        confidence: { overall: 0.95 },
      },
    ],
    events: [{ id: 1, at: T0, actor: "system", event_type: "document.completed", detail: {} }],
    findings: [totalFinding],
  };
  const sheetHistory: DocumentHistory = {
    document_id: "sheet-1",
    versions: [
      {
        version: 1,
        origin: "extracted",
        provider: "deterministic",
        model: null,
        prompt_version: null,
        runtime_ms: null,
        raw_response_digest: null,
        is_current: true,
        created_at: "2026-04-02T10:00:00.000Z",
        created_by: "system",
        data: sheetData as unknown as Record<string, unknown>,
        confidence: { overall: 0.95 },
      },
    ],
    events: [{ id: 2, at: "2026-04-02T10:00:00.000Z", actor: "system", event_type: "document.completed", detail: {} }],
    findings: [],
  };
  const failedHistory: DocumentHistory = {
    document_id: "fail-1",
    versions: [],
    events: [
      {
        id: 3,
        at: "2026-04-03T10:00:00.000Z",
        actor: "system",
        event_type: "document.failed",
        detail: { code: "UNREADABLE_PDF" },
      },
    ],
    findings: [],
  };
  return {
    version: 1,
    generated_at: "2026-04-04T00:00:00.000Z",
    documents: [invSummary, sheetSummary, failedSummary],
    details: { "inv-1": invDetail, "sheet-1": sheetDetail, "fail-1": failedDetail },
    pages: {
      "inv-1": {
        document_id: "inv-1",
        pages: [
          {
            page_no: 1,
            width: 612,
            height: 792,
            source: "text",
            char_count: 100,
            mean_conf: null,
            quality: {},
            blocks_count: 3,
            has_image: true,
          },
        ],
      },
      "sheet-1": {
        document_id: "sheet-1",
        pages: [
          {
            page_no: 1,
            width: 0,
            height: 0,
            source: "sheet",
            char_count: 80,
            mean_conf: null,
            quality: {},
            blocks_count: 0,
            has_image: false,
          },
        ],
      },
      "fail-1": { document_id: "fail-1", pages: [] },
    },
    texts: {
      "inv-1": {
        document_id: "inv-1",
        page_count: 1,
        char_count: 75,
        text: "ACME Supplies Ltd invoice INV-1001 widget components supply total 150.00 USD",
        pages: [
          {
            page_no: 1,
            source: "text",
            text: "ACME Supplies Ltd invoice INV-1001 widget components supply total 150.00 USD",
            char_count: 75,
          },
        ],
      },
      "sheet-1": {
        document_id: "sheet-1",
        page_count: 1,
        char_count: 72,
        text: "office furnishings invoice INV-2002 beta office supplies total 220.00",
        pages: [
          {
            page_no: 1,
            source: "sheet",
            text: "office furnishings invoice INV-2002 beta office supplies total 220.00",
            char_count: 72,
          },
        ],
      },
      "fail-1": { document_id: "fail-1", page_count: 0, char_count: 0, text: "", pages: [] },
    },
    histories: { "inv-1": invHistory, "sheet-1": sheetHistory, "fail-1": failedHistory },
    files: { "inv-1": "files/inv-1.pdf", "sheet-1": "files/sheet-1.csv" },
    page_images: { "inv-1": { "1": "pages/inv-1-1.png" } },
    system_info: systemInfo,
    stats_overview: {
      total_documents: 3,
      by_status: { completed: 2, failed: 1 },
      by_type: { invoice: 1, spreadsheet_invoice: 1 },
      by_review_status: { auto_approved: 1, pending: 1 },
      needs_review: 1,
      total_pages: 2,
      ocr_pages: 0,
      queue_depth: 0,
      jobs: { succeeded: 2, failed: 1 },
      processing_p50_ms: 1200,
      processing_p95_ms: 1370,
      processing_count: 3,
      findings_open: 1,
      findings_by_rule: { TOTAL_MISMATCH: 1 },
      findings_by_severity: { error: 1 },
      top_suppliers: [],
      daily_volume: points,
      generated_at: "2026-04-04T00:00:00.000Z",
    },
    stats_timeseries: {
      days: 14,
      points,
      generated_at: "2026-04-04T00:00:00.000Z",
    },
    reconciliations: [recInitial],
    jobs: [jobInv, jobSheet, jobFailed],
    search_chunks: [
      {
        id: 1,
        document_id: "inv-1",
        chunk_index: 0,
        page_no: 1,
        text: "ACME Supplies Ltd invoice INV-1001 widget components supply total 150.00 USD",
      },
      {
        id: 2,
        document_id: "sheet-1",
        chunk_index: 0,
        page_no: 1,
        text: "office furnishings invoice INV-2002 beta office supplies total 220.00",
      },
    ],
    search_presets: {
      semantic: {
        "widget components supply": [
          searchItem(
            invSummary,
            1,
            0.87,
            { bm25: null, vector: 0.87, rrf: null, rerank: null },
            "ACME Supplies Ltd invoice INV-1001 widget components supply…",
          ),
        ],
        "acme widget": [
          searchItem(
            invSummary,
            1,
            0.81,
            { bm25: null, vector: 0.81, rrf: null, rerank: null },
            "ACME Supplies Ltd invoice INV-1001 widget…",
          ),
        ],
        "ghost query": [
          searchItem(
            summary({ id: "missing-doc", filename: "ghost.pdf" }),
            99,
            0.9,
            { bm25: null, vector: 0.9, rrf: null, rerank: null },
            "ghost",
          ),
          searchItem(
            invSummary,
            1,
            0.5,
            { bm25: null, vector: 0.5, rrf: null, rerank: null },
            "widget",
          ),
        ],
      },
      hybrid: {
        "widget components supply": [
          searchItem(
            invSummary,
            1,
            0.032,
            { bm25: 2.1, vector: 0.87, rrf: 0.032, rerank: null },
            "ACME Supplies Ltd invoice INV-1001 widget components supply…",
          ),
          searchItem(
            sheetSummary,
            2,
            0.016,
            { bm25: null, vector: 0.4, rrf: 0.016, rerank: null },
            "office furnishings invoice INV-2002…",
          ),
        ],
      },
    },
  };
}

// ---------------------------------------------------------------------------
// Test helpers
// ---------------------------------------------------------------------------

interface MemoryStorage extends Storage {
  dump(): Record<string, string>;
}

function memoryStorage(): MemoryStorage {
  const map = new Map<string, string>();
  return {
    get length() {
      return map.size;
    },
    clear: () => map.clear(),
    getItem: (key: string) => (map.has(key) ? (map.get(key) as string) : null),
    key: (index: number) => Array.from(map.keys())[index] ?? null,
    removeItem: (key: string) => {
      map.delete(key);
    },
    setItem: (key: string, value: string) => {
      map.set(key, String(value));
    },
    dump: () => Object.fromEntries(map.entries()),
  };
}

function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error("read error"));
    reader.readAsText(blob);
  });
}

async function expectApiError(
  promise: Promise<unknown>,
  status: number,
  code: string,
): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(status);
    expect(apiError.code).toBe(code);
    return apiError;
  }
  throw new Error(`Expected ApiError ${status} ${code}`);
}

function makeFile(name: string, content = "hello", lastModified = 1): File {
  return new File([content], name, { type: "application/octet-stream", lastModified });
}

function makeApi(options: { storage?: Storage | null; now?: () => number } = {}) {
  return createDemoApiFromSnapshot(makeSnapshot(), {
    storage: options.storage === undefined ? null : options.storage,
    now: options.now,
  });
}

// ---------------------------------------------------------------------------
// Documents: list / get / pages / text / history / delete
// ---------------------------------------------------------------------------

describe("demoApi documents", () => {
  it("lists documents with filters, whitelist sorting and pagination", async () => {
    const api = makeApi();
    const all = await api.listDocuments();
    expect(all.total).toBe(3);
    expect(all.limit).toBe(20);
    expect(all.offset).toBe(0);
    // default: created_at desc, id desc tiebreak
    expect(all.items.map((doc) => doc.id)).toEqual(["fail-1", "sheet-1", "inv-1"]);

    const page = await api.listDocuments({ limit: 1, offset: 1 });
    expect(page.total).toBe(3);
    expect(page.items.map((doc) => doc.id)).toEqual(["sheet-1"]);

    const byTotal = await api.listDocuments({ sort: "total", order: "desc" });
    expect(byTotal.items.map((doc) => doc.id)).toEqual(["sheet-1", "inv-1", "fail-1"]); // null last
    const byTotalAsc = await api.listDocuments({ sort: "total", order: "asc" });
    expect(byTotalAsc.items.map((doc) => doc.id)).toEqual(["inv-1", "sheet-1", "fail-1"]);

    expect((await api.listDocuments({ status: "failed" })).items.map((d) => d.id)).toEqual(["fail-1"]);
    expect((await api.listDocuments({ needs_review: true })).items.map((d) => d.id)).toEqual(["inv-1"]);
    expect((await api.listDocuments({ doc_type: "spreadsheet_invoice" })).items.map((d) => d.id)).toEqual(["sheet-1"]);
    expect((await api.listDocuments({ supplier: "acme sup" })).items.map((d) => d.id)).toEqual(["inv-1"]);
    expect((await api.listDocuments({ supplier: "ACME-SUPPLIES" })).items.map((d) => d.id)).toEqual(["inv-1"]);
    expect((await api.listDocuments({ currency: "usd" })).total).toBe(2);
    expect((await api.listDocuments({ invoice_date_from: "2026-04-02" })).items.map((d) => d.id)).toEqual(["sheet-1"]);
    expect((await api.listDocuments({ invoice_date_to: "2026-04-01" })).items.map((d) => d.id)).toEqual(["inv-1"]);
    expect((await api.listDocuments({ total_min: 160, total_max: 220 })).items.map((d) => d.id)).toEqual(["sheet-1"]);
    expect((await api.listDocuments({ created_from: "2026-04-02", created_to: "2026-04-03" })).total).toBe(2);
    expect((await api.listDocuments({ has_findings: true })).items.map((d) => d.id)).toEqual(["inv-1"]);
    expect((await api.listDocuments({ has_findings: false })).total).toBe(2);
    expect((await api.listDocuments({ validation_rule: "TOTAL_MISMATCH" })).items.map((d) => d.id)).toEqual(["inv-1"]);
    expect((await api.listDocuments({ validation_rule: "LINE_ITEM_MATH" })).total).toBe(0);
    expect((await api.listDocuments({ limit: 500 })).limit).toBe(100);

    await expectApiError(api.listDocuments({ sort: "bogus" as never }), 422, "VALIDATION_ERROR");
  });

  it("gets details, 404s unknown ids and returns pages/text/history", async () => {
    const api = makeApi();
    const detail = await api.getDocument("inv-1");
    expect(detail.id).toBe("inv-1");
    expect(detail.extraction?.data.invoice_number).toBe("INV-1001");
    expect(detail.findings).toHaveLength(1);
    expect(detail.records).toHaveLength(1);
    expect(detail.records[0].findings[0].rule_code).toBe("TOTAL_MISMATCH");

    const failed = await api.getDocument("fail-1");
    expect(failed.extraction).toBeNull();
    expect(failed.records).toEqual([]);

    const error = await expectApiError(api.getDocument("nope"), 404, "NOT_FOUND");
    expect(error.message).toBe("Document not found");
    await expectApiError(api.getDocumentPages("nope"), 404, "NOT_FOUND");
    await expectApiError(api.getDocumentText("nope"), 404, "NOT_FOUND");
    await expectApiError(api.getDocumentHistory("nope"), 404, "NOT_FOUND");
    await expectApiError(api.getDocumentStatus("nope"), 404, "NOT_FOUND");

    const pages = await api.getDocumentPages("inv-1");
    expect(pages.pages[0]).toMatchObject({ page_no: 1, has_image: true, source: "text" });
    const sheetPages = await api.getDocumentPages("sheet-1");
    expect(sheetPages.pages[0].has_image).toBe(false);
    const text = await api.getDocumentText("inv-1");
    expect(text.text).toContain("INV-1001");
    const history = await api.getDocumentHistory("inv-1");
    expect(history.versions).toHaveLength(1);
    expect(history.events[0].event_type).toBe("document.completed");
    expect(history.findings.map((f) => f.id)).toEqual([101]);
  });

  it("asset URL helpers resolve snapshot paths through APP_BASE", async () => {
    const api = makeApi();
    const base = APP_BASE.endsWith("/") ? APP_BASE : `${APP_BASE}/`;
    expect(api.documentFileUrl("inv-1")).toBe(`${base}demo/files/inv-1.pdf`);
    expect(api.pageImageUrl("inv-1", 1)).toBe(`${base}demo/pages/inv-1-1.png`);
    expect(api.pageImageUrl("inv-1", 1, 150)).toBe(`${base}demo/pages/inv-1-1.png`);
    expect(api.pageImageUrl("inv-1", 2)).toBe("");
    expect(api.pageImageUrl("sheet-1", 1)).toBe("");
    expect(api.documentFileUrl("fail-1")).toBe(""); // no original stored for the failed fixture
    await api.deleteDocument("inv-1");
    expect(api.documentFileUrl("inv-1")).toBe("");
    expect(api.pageImageUrl("inv-1", 1)).toBe("");
  });

  it("deleteDocument cascades and refuses processing documents", async () => {
    const api = makeApi();
    await api.deleteDocument("inv-1");
    await expectApiError(api.getDocument("inv-1"), 404, "NOT_FOUND");
    expect((await api.listDocuments()).total).toBe(2);
    expect((await api.listReconciliations()).total).toBe(0);
    expect((await api.listJobs()).items.map((job) => job.id)).toEqual(["j-fail", "j-sheet"]);
    await expectApiError(api.deleteDocument("inv-1"), 404, "NOT_FOUND");

    // failed documents can be deleted; queued ones cannot
    await api.deleteDocument("fail-1");
    expect((await api.listDocuments()).total).toBe(1);

    const [uploaded] = (await api.uploadDocuments([makeFile("new.pdf")])).documents;
    await expectApiError(api.deleteDocument(uploaded.id), 409, "WRONG_STATE");
  });
});

// ---------------------------------------------------------------------------
// Corrections, findings, revalidation, approval
// ---------------------------------------------------------------------------

describe("demoApi corrections & findings", () => {
  it("patchExtraction creates a manual version and clears TOTAL_MISMATCH when total is fixed", async () => {
    const api = makeApi();
    const updated = await api.patchExtraction("inv-1", {
      fields: { total: 120 },
      reason: "corrected total",
    });
    expect(updated.total).toBe(120);
    expect(updated.extraction?.version).toBe(2);
    expect(updated.extraction?.origin).toBe("manual");
    expect(updated.extraction?.provider).toBe("manual");
    expect(updated.extraction?.data.total).toBe(120);
    expect(updated.extraction?.confidence.total).toBe(1);
    expect(updated.extraction?.evidence.total?.[0]).toMatchObject({ source: "manual" });
    expect(updated.needs_review).toBe(false);
    expect(updated.review_status).toBe("auto_approved");
    expect(updated.findings).toHaveLength(1);
    expect(updated.findings[0]).toMatchObject({
      id: 101,
      status: "resolved",
      resolved_by: "system-auto",
      resolution_note: "Auto-resolved: condition no longer present",
    });

    const history = await api.getDocumentHistory("inv-1");
    expect(history.versions).toHaveLength(2);
    expect(history.versions[0].is_current).toBe(false);
    expect(history.versions[1]).toMatchObject({ version: 2, origin: "manual", is_current: true });
    expect(history.events.at(-1)?.event_type).toBe("extraction.updated");
    expect(history.events.at(-1)?.detail).toMatchObject({
      version: 2,
      changed_fields: ["total"],
      reason: "corrected total",
      needs_review: false,
    });
    expect((await api.listDocuments({ has_findings: true })).total).toBe(0);
  });

  it("patchExtraction validates fields/state and skips no-op edits", async () => {
    const api = makeApi();
    await expectApiError(
      api.patchExtraction("inv-1", { fields: { bogus: 1 } as never }),
      422,
      "VALIDATION_ERROR",
    );
    await expectApiError(
      api.patchExtraction("inv-1", { fields: { currency: "dollars" } }),
      422,
      "VALIDATION_ERROR",
    );
    await expectApiError(
      api.patchExtraction("fail-1", { fields: { total: 10 } }),
      409,
      "WRONG_STATE",
    );
    await expectApiError(api.patchExtraction("nope", { fields: { total: 10 } }), 404, "NOT_FOUND");

    const noop = await api.patchExtraction("inv-1", { fields: { total: 150 } });
    expect(noop.extraction?.version).toBe(1);
    expect((await api.getDocumentHistory("inv-1")).versions).toHaveLength(1);

    // line_items edit → new version + LINE_ITEM_MATH draft
    const edited = await api.patchExtraction("inv-1", {
      fields: { total: 120 },
      line_items: [{ description: "Widget A", quantity: 2, unit_price: 100, amount: 100 }],
    });
    expect(edited.extraction?.version).toBe(2);
    expect(edited.extraction?.data.line_items).toHaveLength(1);
    expect(edited.extraction?.data.line_items[0]).toMatchObject({
      line_no: 1,
      quantity: 2,
      unit_price: 100,
      amount: 100,
    });
    const codes = edited.findings.filter((f) => f.status === "open").map((f) => f.rule_code);
    expect(codes).toContain("LINE_ITEM_MATH");
    expect(codes).not.toContain("TOTAL_MISMATCH");
    expect(edited.needs_review).toBe(true);
    expect(edited.review_status).toBe("pending");
  });

  it("resolveFinding requires a note, sets status, and updates the review state", async () => {
    const api = makeApi();
    const error = await expectApiError(
      api.resolveFinding("inv-1", 101, { action: "resolve", note: "  " }),
      422,
      "VALIDATION_ERROR",
    );
    expect(error.message).toBe("A resolution note is required");

    const resolved = await api.resolveFinding("inv-1", 101, {
      action: "resolve",
      note: "Checked against the PDF; tax is 20.",
    });
    expect(resolved).toMatchObject({
      id: 101,
      status: "resolved",
      resolution_note: "Checked against the PDF; tax is 20.",
      resolved_by: "user",
    });
    expect(resolved.resolved_at).toBeTruthy();
    const detail = await api.getDocument("inv-1");
    expect(detail.needs_review).toBe(false);
    expect(detail.review_status).toBe("auto_approved");
    expect((await api.listDocuments({ needs_review: true })).total).toBe(0);
    const history = await api.getDocumentHistory("inv-1");
    expect(history.events.at(-1)?.event_type).toBe("finding.resolved");

    await expectApiError(
      api.resolveFinding("inv-1", 101, { action: "ignore", note: "again" }),
      409,
      "FINDING_NOT_OPEN",
    );
    await expectApiError(
      api.resolveFinding("inv-1", 9999, { action: "ignore", note: "x" }),
      404,
      "NOT_FOUND",
    );
  });

  it("ignore keeps the finding ignored across revalidation, and approval is blocked while open", async () => {
    const api = makeApi();
    const blocked = await expectApiError(api.approveDocument("inv-1"), 409, "OPEN_FINDINGS");
    expect(blocked.message).toContain("1 open blocking finding");
    await expectApiError(api.approveDocument("fail-1"), 409, "WRONG_STATE");

    const ignored = await api.resolveFinding("inv-1", 101, {
      action: "ignore",
      note: "Known supplier quirk",
    });
    expect(ignored.status).toBe("ignored");
    expect((await api.getDocument("inv-1")).needs_review).toBe(false);

    // Rule still fires, but the ignored row stays ignored (kept_ignored).
    const reval = await api.revalidateDocument("inv-1");
    expect(reval.diff).toMatchObject({ kept_ignored: 1, created: 0, auto_resolved: 0 });
    expect(reval.needs_review).toBe(false);
    expect(reval.review_status).toBe("auto_approved");
    expect(reval.records).toBe(1);
    expect(reval.findings).toBe(1);

    const approved = await api.approveDocument("inv-1");
    expect(approved).toEqual({
      document_id: "inv-1",
      review_status: "approved",
      needs_review: false,
    });
    const history = await api.getDocumentHistory("inv-1");
    expect(history.events.at(-1)?.event_type).toBe("document.approved");
    expect(history.findings).toHaveLength(1); // no duplicate row created

    // Approving again is idempotent (no extra event)
    await api.approveDocument("inv-1");
    expect((await api.getDocumentHistory("inv-1")).events.filter((e) => e.event_type === "document.approved")).toHaveLength(1);

    // Manual resolution + approval path (fresh instance)
    const api2 = makeApi();
    await api2.resolveFinding("inv-1", 101, { action: "resolve", note: "ok" });
    expect((await api2.approveDocument("inv-1")).review_status).toBe("approved");
  });

  it("revalidateDocument recomputes missing fields and cross-document mismatches", async () => {
    const api = makeApi();
    const sheet = await api.revalidateDocument("sheet-1");
    expect(sheet.records).toBe(1);
    expect(sheet.needs_review).toBe(true);
    expect(sheet.review_status).toBe("pending");
    expect(sheet.diff.created).toBeGreaterThan(0);
    const sheetDetail = await api.getDocument("sheet-1");
    const cross = sheetDetail.findings.filter((f) => f.rule_code === "CROSS_DOC_MISMATCH");
    expect(cross.length).toBeGreaterThan(0);
    expect(cross.every((f) => f.status === "open" && f.blocks_auto_approval)).toBe(true);
    expect(cross.some((f) => f.detail?.reconciliation_id === "rec-1")).toBe(true);

    // Fixing a missing required field clears MISSING_REQUIRED_FIELD on revalidation
    const missing = await api.patchExtraction("inv-1", {
      fields: { invoice_number: null },
    });
    const missingOpen = missing.findings.filter(
      (f) => f.rule_code === "MISSING_REQUIRED_FIELD" && f.status === "open",
    );
    expect(missingOpen).toHaveLength(1);
    expect(missingOpen[0].field).toBe("invoice_number");
    const fixed = await api.patchExtraction("inv-1", { fields: { invoice_number: "INV-1001" } });
    const missingAfter = fixed.findings.filter((f) => f.rule_code === "MISSING_REQUIRED_FIELD");
    expect(missingAfter.every((f) => f.status !== "open")).toBe(true);

    await expectApiError(api.revalidateDocument("fail-1"), 409, "WRONG_STATE");
    await expectApiError(api.revalidateDocument("nope"), 404, "NOT_FOUND");
  });
});

// ---------------------------------------------------------------------------
// Reconciliation
// ---------------------------------------------------------------------------

describe("demoApi reconciliation", () => {
  it("lists and filters the snapshot reconciliation", async () => {
    const api = makeApi();
    const all = await api.listReconciliations();
    expect(all.total).toBe(1);
    expect(all.items[0].id).toBe("rec-1");
    expect((await api.listReconciliations({ document_id: "inv-1" })).total).toBe(1);
    expect((await api.listReconciliations({ document_id: "sheet-1" })).total).toBe(1);
    expect((await api.listReconciliations({ document_id: "fail-1" })).total).toBe(0);
    expect((await api.listReconciliations({ status: "mismatched" })).total).toBe(0);
    expect((await api.listReconciliations({ batch_id: "other" })).total).toBe(0);
    expect((await api.listReconciliations({ limit: 1, offset: 1 })).items).toEqual([]);
  });

  it("createReconciliation compares fields/line items and adds CROSS_DOC_MISMATCH", async () => {
    const api = makeApi();
    const row = await api.createReconciliation({
      source_document_id: "sheet-1",
      target_document_id: "inv-1",
    });
    expect(row.id).not.toBe("rec-1");
    expect(row.source_document_id).toBe("sheet-1");
    expect(row.target_document_id).toBe("inv-1");
    expect(row.created_by).toBe("user");
    expect(["partial", "mismatched"]).toContain(row.status);
    expect(row.status).not.toBe("matched");
    expect(row.score).toBeGreaterThan(0);
    expect(row.score).toBeLessThan(1);

    const total = row.field_results.find((f) => f.field === "total");
    expect(total).toMatchObject({ status: "mismatch", source_value: "220.00", target_value: "150.00" });
    expect(row.field_results.find((f) => f.field === "currency")).toMatchObject({ status: "match" });
    expect(row.field_results.find((f) => f.field === "supplier_name")?.status).toBe("mismatch");
    expect(row.line_item_results.source_count).toBe(1);
    expect(row.line_item_results.target_count).toBe(1);
    expect(row.line_item_results.unmatched_source).toHaveLength(1);
    expect(row.line_item_results.unmatched_target).toHaveLength(1);

    // replacement, not duplication
    const list = await api.listReconciliations({ document_id: "sheet-1" });
    expect(list.total).toBe(1);
    expect(list.items[0].id).toBe(row.id);

    const sheet = await api.getDocument("sheet-1");
    const cross = sheet.findings.filter((f) => f.rule_code === "CROSS_DOC_MISMATCH" && f.status === "open");
    expect(cross.length).toBeGreaterThan(0);
    expect(cross.some((f) => f.field === "total")).toBe(true);
    expect(sheet.needs_review).toBe(true);
    expect(sheet.review_status).toBe("pending");

    // identical records → matched, and stale CROSS_DOC_MISMATCH rows auto-resolve
    const matched = await api.createReconciliation({
      source_document_id: "inv-1",
      target_document_id: "inv-1",
      source_record_index: 0,
      target_record_index: 1,
    }).catch((error: unknown) => error);
    expect(matched).toBeInstanceOf(ApiError); // record 1 doesn't exist
    await expectApiError(
      api.createReconciliation({ source_document_id: "inv-1", target_document_id: "inv-1" }),
      422,
      "SAME_DOCUMENT",
    );
    await expectApiError(
      api.createReconciliation({ source_document_id: "sheet-1", target_document_id: "fail-1" }),
      409,
      "WRONG_STATE",
    );
    await expectApiError(
      api.createReconciliation({ source_document_id: "missing", target_document_id: "inv-1" }),
      404,
      "NOT_FOUND",
    );
    await expectApiError(
      api.createReconciliation({
        source_document_id: "sheet-1",
        target_document_id: "inv-1",
        batch_id: "no-such-batch",
      }),
      404,
      "BATCH_NOT_FOUND",
    );
  });

  it("a matched reconciliation clears CROSS_DOC_MISMATCH after fixing the source data", async () => {
    const api = makeApi();
    // make the sheet data identical to the invoice, then reconcile
    await api.patchExtraction("sheet-1", {
      fields: {
        invoice_number: "INV-1001",
        invoice_date: "2026-04-01",
        supplier_name: "Acme Supplies Ltd",
        customer_name: "Globex Corp",
        currency: "USD",
        subtotal: 100,
        tax: 20,
        total: 120,
      },
      line_items: [{ description: "Widget A", quantity: 1, unit_price: 100, tax_rate: 20, amount: 100 }],
    });
    // invoice still has TOTAL_MISMATCH at total 150; align all fields first
    await api.patchExtraction("inv-1", { fields: { total: 120 } });
    const row = await api.createReconciliation({
      source_document_id: "sheet-1",
      target_document_id: "inv-1",
    });
    expect(row.status).toBe("matched");
    expect(row.score).toBe(1);
    expect(row.field_results.every((f) => f.status === "match")).toBe(true);
    expect(row.line_item_results.status).toBe("matched");

    const sheet = await api.getDocument("sheet-1");
    expect(sheet.findings.some((f) => f.rule_code === "CROSS_DOC_MISMATCH" && f.status === "open")).toBe(false);
    expect(sheet.needs_review).toBe(false);
  });

  it("autoReconcile matches spreadsheets to invoices by invoice number and validates batches", async () => {
    const api = makeApi();
    // No natural match yet (different invoice numbers, suppliers, totals)
    const none = await api.autoReconcile();
    expect(none.created).toBe(0);
    await expectApiError(api.autoReconcile({ batch_id: "nope" }), 404, "BATCH_NOT_FOUND");

    // Align the invoice number only → match by number
    await api.patchExtraction("inv-1", { fields: { invoice_number: "INV-2002" } });
    const auto = await api.autoReconcile();
    expect(auto.created).toBe(1);
    expect(auto.reconciliation_ids).toEqual(["demo-rec-1"]);
    expect(auto.reconciliations[0]).toMatchObject({
      source_document_id: "sheet-1",
      target_document_id: "inv-1",
      created_by: "auto",
    });
    const list = await api.listReconciliations({ document_id: "inv-1" });
    expect(list.total).toBe(1);
    expect(list.items[0].id).toBe("demo-rec-1");
  });
});

// ---------------------------------------------------------------------------
// Upload + simulated pipeline, reprocess, jobs
// ---------------------------------------------------------------------------

describe("demoApi uploads & simulation", () => {
  it("uploads two files lazily queued, dedupes, and completes on elapsed time", async () => {
    let now = Date.parse("2026-05-01T00:00:00.000Z");
    const api = makeApi({ now: () => now });
    const progress: number[] = [];
    const first = makeFile("scan.pdf", "pdf-bytes", 111);
    const response = await api.uploadDocuments([first], "May batch", (percent) => progress.push(percent));
    expect(response.documents).toHaveLength(1);
    expect(response.duplicates).toHaveLength(0);
    expect(progress.at(-1)).toBe(100);
    const uploaded = response.documents[0];
    expect(uploaded).toMatchObject({
      id: "demo-doc-1",
      filename: "scan.pdf",
      extension: ".pdf",
      status: "queued",
      stage: "queued",
      progress: 0,
      batch_id: "demo-batch-1",
      needs_review: false,
      review_status: "pending",
    });

    // same file (same name|size|lastModified) → duplicate, not a new document
    const dup = await api.uploadDocuments([first]);
    expect(dup.documents).toHaveLength(0);
    expect(dup.duplicates).toHaveLength(1);
    expect(dup.duplicates[0]).toMatchObject({ id: "demo-doc-1", duplicate_of: "demo-doc-1" });

    expect((await api.getDocumentStatus(uploaded.id)).status).toBe("queued");
    now += 700;
    const processing = await api.getDocumentStatus(uploaded.id);
    expect(processing.status).toBe("processing");
    expect(processing.progress).toBeGreaterThanOrEqual(5);
    expect(processing.progress).toBeLessThan(100);
    expect(["extracting_text", "extracting_fields", "validating", "indexing"]).toContain(processing.stage);
    const running = await api.getJob((await api.listJobs({ document_id: uploaded.id })).items[0].id);
    expect(running.status).toBe("running");

    now += 4000;
    const done = await api.getDocumentStatus(uploaded.id);
    expect(done).toMatchObject({ status: "completed", stage: "done", progress: 100, needs_review: false, review_status: "auto_approved" });
    const detail = await api.getDocument(uploaded.id);
    expect(detail.extraction?.origin).toBe("extracted");
    expect(detail.extraction?.data.invoice_number).toBe("DEMO-0001");
    expect(detail.extraction?.data.supplier_name).toBe("Scan");
    expect(detail.extraction?.data.total).toBe(110);
    expect(detail.findings).toEqual([]); // consistent synthetic data → no findings
    expect(detail.batch_id).toBe("demo-batch-1");
    const job = await api.getJob(running.id);
    expect(job.status).toBe("succeeded");
    expect(job.finished_at).toBeTruthy();
    expect((await api.listDocuments({ batch_id: "demo-batch-1" })).total).toBe(1);

    // persisted state survives a reload without advancing time
    expect((await api.getDocument(uploaded.id)).status).toBe("completed");
  });

  it("marks suspicious uploads failed and rejects invalid uploads", async () => {
    let now = Date.parse("2026-05-01T00:00:00.000Z");
    const api = makeApi({ now: () => now });
    const bad = (await api.uploadDocuments([makeFile("truncated.pdf", "not a pdf")])).documents[0];
    expect(bad.status).toBe("queued");
    now += 3500;
    const status = await api.getDocumentStatus(bad.id);
    expect(status).toMatchObject({ status: "failed", stage: "failed", error_code: "UNREADABLE_PDF" });
    const detail = await api.getDocument(bad.id);
    expect(detail.extraction).toBeNull();
    expect(detail.error_message).toContain("truncated.pdf");
    const failedJobs = await api.listJobs({ document_id: bad.id, status: "failed" });
    expect(failedJobs.total).toBe(1);
    expect(failedJobs.items[0]).toMatchObject({ type: "process", error_code: "UNREADABLE_PDF" });

    await expectApiError(api.uploadDocuments([]), 400, "NO_FILES");
    await expectApiError(api.uploadDocuments([makeFile("virus.exe")]), 415, "UNSUPPORTED_TYPE");
    await expectApiError(api.uploadDocuments([makeFile("empty.pdf", "")]), 422, "EMPTY_FILE");
    await expectApiError(
      api.uploadDocuments(Array.from({ length: 21 }, (_, i) => makeFile(`f${i}.pdf`, "x"))),
      400,
      "TOO_MANY_FILES",
    );
  });

  it("reprocessDocument on a failed document simulates completion with a synthetic extraction", async () => {
    let now = Date.parse("2026-05-01T00:00:00.000Z");
    const api = makeApi({ now: () => now });
    const started = await api.reprocessDocument("fail-1");
    expect(started.status).toBe("queued");
    expect(started.document_id).toBe("fail-1");
    expect(started.job_id).toBe("demo-job-1");
    await expectApiError(api.reprocessDocument("fail-1"), 409, "ALREADY_PROCESSING");
    await expectApiError(api.approveDocument("fail-1"), 409, "WRONG_STATE");

    now += 800;
    const mid = await api.getDocumentStatus("fail-1");
    expect(mid.status).toBe("processing");
    now += 3000;
    const done = await api.getDocument("fail-1");
    expect(done.status).toBe("completed");
    expect(done.error_code).toBeNull();
    expect(done.extraction?.data.invoice_number).toBe("DEMO-0001");
    expect(done.review_status).toBe("auto_approved");
    expect(done.needs_review).toBe(false);
    const job = await api.getJob(started.job_id);
    expect(job).toMatchObject({ type: "reprocess", status: "succeeded" });
    const history = await api.getDocumentHistory("fail-1");
    expect(history.versions).toHaveLength(1);
    const events = history.events.map((e) => e.event_type);
    expect(events).toContain("document.reprocess_requested");
    expect(events).toContain("document.completed");

    // Reprocessing a completed doc creates a new version but keeps its data
    const again = await api.reprocessDocument("inv-1");
    now += 4000;
    const inv = await api.getDocument("inv-1");
    expect(inv.status).toBe("completed");
    expect(inv.extraction?.version).toBe(2);
    expect(inv.extraction?.data.total).toBe(150); // manual/current data preserved
    expect((await api.getJob(again.job_id)).status).toBe("succeeded");
    await expectApiError(api.reprocessDocument("nope"), 404, "NOT_FOUND");
  });

  it("lists jobs and reprocesses failed jobs one retry per document", async () => {
    let now = Date.parse("2026-05-01T00:00:00.000Z");
    const api = makeApi({ now: () => now });
    const all = await api.listJobs();
    expect(all.total).toBe(3);
    expect(all.items.map((job) => job.id)).toEqual(["j-fail", "j-sheet", "j-inv"]);
    expect((await api.listJobs({ status: "failed" })).items.map((job) => job.id)).toEqual(["j-fail"]);
    expect((await api.listJobs({ type: "process", limit: 1 })).items).toHaveLength(1);
    expect((await api.listJobs({ queue: "doc", offset: 2 })).total).toBe(3);

    await expectApiError(api.getJob("missing"), 404, "NOT_FOUND");
    await expectApiError(api.reprocessJob("j-inv"), 409, "JOB_NOT_FAILED");
    await expectApiError(api.reprocessJob("missing"), 404, "NOT_FOUND");

    const retry = await api.reprocessJob("j-fail");
    expect(retry).toEqual({
      source_job_id: "j-fail",
      job_id: "demo-job-1",
      document_id: "fail-1",
      status: "queued",
    });
    await expectApiError(api.reprocessJob("j-fail"), 409, "ALREADY_PROCESSING");
    expect((await api.getJob("j-fail")).status).toBe("failed"); // original kept in history

    now += 4000;
    expect((await api.getDocumentStatus("fail-1")).status).toBe("completed");
    expect((await api.getJob("demo-job-1")).status).toBe("succeeded");

    // bulk retry on a fresh instance
    const api2 = makeApi({ now: () => now });
    const bulk = await api2.reprocessFailedJobs();
    expect(bulk.requeued).toBe(1);
    expect(bulk.jobs).toHaveLength(1);
    expect(bulk.jobs[0]).toMatchObject({ source_job_id: "j-fail", document_id: "fail-1", status: "queued" });
    expect((await api2.reprocessFailedJobs()).requeued).toBe(0); // doc already queued
    now += 4000;
    expect((await api2.getDocumentStatus("fail-1")).status).toBe("completed");
    expect((await api2.reprocessFailedJobs()).requeued).toBe(0);
  });
});

// ---------------------------------------------------------------------------
// Search
// ---------------------------------------------------------------------------

describe("demoApi search", () => {
  it("keyword mode returns MiniSearch hits with snippets and score breakdowns", async () => {
    const api = makeApi();
    const res = await api.searchDocuments({ q: "widget components", mode: "keyword" });
    expect(res.mode).toBe("keyword");
    expect(res.degraded).toBe(false);
    expect(res.reranked).toBe(false);
    expect(res.lexical_backend).toBe("minisearch");
    expect(res.total).toBeGreaterThanOrEqual(1);
    expect(res.items[0].document_id).toBe("inv-1");
    expect(res.items[0].document.supplier_name).toBe("Acme Supplies Ltd");
    expect(res.items[0].snippet.toLowerCase()).toContain("widget");
    expect(res.items[0].score).toBeGreaterThan(0);
    expect(res.items[0].score_breakdown.bm25).toBe(res.items[0].score);
    expect(res.items[0].score_breakdown.vector).toBeNull();
    expect(res.items[0].score_breakdown.rrf).toBeNull();
    expect(res.items[0].score_breakdown.rerank).toBeNull();
    expect(typeof res.took_ms).toBe("number");
    expect(res.took_ms).toBeGreaterThanOrEqual(0);

    const sheet = await api.searchDocuments({ q: "furnishings", mode: "keyword" });
    expect(sheet.items.some((item) => item.document_id === "sheet-1")).toBe(true);
    expect(sheet.items.some((item) => item.document_id === "inv-1")).toBe(false);
    const byNumber = await api.searchDocuments({ q: "INV-2002", mode: "keyword" });
    expect(byNumber.items.some((item) => item.document_id === "sheet-1")).toBe(true);
  });

  it("applies FR-5 filters and reports current summaries", async () => {
    const api = makeApi();
    const filtered = await api.searchDocuments({ q: "invoice", mode: "keyword", supplier: "beta" });
    expect(filtered.total).toBeGreaterThan(0);
    expect(filtered.items.every((item) => item.document_id === "sheet-1")).toBe(true);

    const none = await api.searchDocuments({ q: "widget", mode: "keyword", currency: "EUR" });
    expect(none.total).toBe(0);
    expect(none.items).toEqual([]);
    expect((await api.searchDocuments({ q: "widget", mode: "keyword", status: "failed" })).total).toBe(0);
    expect((await api.searchDocuments({ q: "widget", mode: "keyword", needs_review: true })).total).toBeGreaterThan(0);
    expect((await api.searchDocuments({ q: "widget", mode: "keyword", needs_review: false })).total).toBe(0);
    expect((await api.searchDocuments({ q: "invoice", mode: "keyword", has_findings: true })).items.every((i) => i.document_id === "inv-1")).toBe(true);
    expect((await api.searchDocuments({ q: "invoice", mode: "keyword", validation_rule: "TOTAL_MISMATCH" })).items.every((i) => i.document_id === "inv-1")).toBe(true);
    expect((await api.searchDocuments({ q: "invoice", mode: "keyword", total_min: 200 })).items.every((i) => i.document_id === "sheet-1")).toBe(true);
  });

  it("semantic mode uses normalized presets and falls back degraded to keyword", async () => {
    const api = makeApi();
    const preset = await api.searchDocuments({ q: "  Widget   COMPONENTS supply ", mode: "semantic" });
    expect(preset.degraded).toBe(false);
    expect(preset.total).toBe(1);
    expect(preset.items[0].document_id).toBe("inv-1");
    expect(preset.items[0].score).toBe(0.87);
    expect(preset.items[0].score_breakdown).toEqual({ bm25: null, vector: 0.87, rrf: null, rerank: null });

    const fallback = await api.searchDocuments({ q: "office furnishings", mode: "semantic" });
    expect(fallback.degraded).toBe(true);
    expect(fallback.items.length).toBeGreaterThan(0);
    expect(fallback.items[0].document_id).toBe("sheet-1");
    expect(fallback.items[0].score_breakdown.vector).toBeNull();
    expect(fallback.items[0].score_breakdown.bm25).toBe(fallback.items[0].score);

    // Preset items rehydrate the live summary and drop deleted/missing documents
    const ghost = await api.searchDocuments({ q: "ghost query", mode: "semantic" });
    expect(ghost.items.map((item) => item.document_id)).toEqual(["inv-1"]);
    await api.patchExtraction("inv-1", { fields: { supplier_name: "Zeta Corp" } });
    const hydrated = await api.searchDocuments({ q: "widget components supply", mode: "semantic" });
    expect(hydrated.items[0].document.supplier_name).toBe("Zeta Corp");

    const requestedRerank = await api.searchDocuments({
      q: "widget components supply",
      mode: "semantic",
      rerank: true,
    });
    expect(requestedRerank.reranked).toBe(false);
    expect(requestedRerank.degraded).toBe(true);
  });

  it("hybrid mode uses cached presets or fuses keyword + semantic legs with RRF", async () => {
    const api = makeApi();
    const preset = await api.searchDocuments({ q: "widget components supply", mode: "hybrid" });
    expect(preset.degraded).toBe(false);
    expect(preset.total).toBe(2);
    expect(preset.items.map((item) => item.document_id)).toEqual(["inv-1", "sheet-1"]);
    expect(preset.items[0].score_breakdown).toMatchObject({ bm25: 2.1, vector: 0.87, rrf: 0.032, rerank: null });
    expect(preset.items[0].score).toBe(0.032);

    // semantic preset exists ("acme widget"), hybrid preset does not → RRF fusion
    const fused = await api.searchDocuments({ q: "acme widget", mode: "hybrid" });
    expect(fused.degraded).toBe(false);
    expect(fused.items[0].document_id).toBe("inv-1");
    expect(fused.items[0].score_breakdown.rrf).toBeGreaterThan(0);
    expect(fused.items[0].score).toBe(fused.items[0].score_breakdown.rrf);
    expect(fused.items[0].score_breakdown.bm25).not.toBeNull();
    expect(fused.items[0].score_breakdown.vector).toBe(0.81);

    // no presets at all → keyword-only fusion flagged degraded
    const degraded = await api.searchDocuments({ q: "office furnishings", mode: "hybrid" });
    expect(degraded.degraded).toBe(true);
    expect(degraded.items[0].document_id).toBe("sheet-1");
    expect(degraded.items[0].score_breakdown.rrf).toBeGreaterThan(0);
    expect(degraded.items[0].score_breakdown.bm25).not.toBeNull();
    expect(degraded.items[0].score_breakdown.vector).toBeNull();

    // default mode is hybrid
    const omitted = await api.searchDocuments({ q: "office furnishings" });
    expect(omitted.mode).toBe("hybrid");
  });

  it("paginates with demo cursors, rejects bad cursors, and reindexes edits", async () => {
    const api = makeApi();
    const first = await api.searchDocuments({ q: "invoice", mode: "keyword", limit: 1 });
    expect(first.total).toBeGreaterThanOrEqual(2);
    expect(first.items).toHaveLength(1);
    expect(first.limit).toBe(1);
    expect(first.next_cursor).toBe("demo:1");

    const seen = new Set<string>([`${first.items[0].document_id}:${first.items[0].chunk_id}`]);
    let cursor: string | null = first.next_cursor;
    let pages = 1;
    while (cursor) {
      const next = await api.searchDocuments({ q: "invoice", mode: "keyword", limit: 1, cursor });
      expect(next.items).toHaveLength(1);
      seen.add(`${next.items[0].document_id}:${next.items[0].chunk_id}`);
      cursor = next.next_cursor;
      pages += 1;
      if (pages > 20) throw new Error("cursor loop");
    }
    expect(pages).toBe(first.total);
    expect(seen.size).toBe(first.total);

    await expectApiError(
      api.searchDocuments({ q: "invoice", mode: "keyword", cursor: "bogus" }),
      422,
      "INVALID_CURSOR",
    );
    await expectApiError(api.searchDocuments({ q: "   ", mode: "keyword" }), 422, "VALIDATION_ERROR");
    await expectApiError(
      api.searchDocuments({ q: "invoice", mode: "fuzzy" as never }),
      422,
      "VALIDATION_ERROR",
    );

    // Edits are searchable after the lazy index rebuild (synthetic canonical chunk)
    await api.patchExtraction("inv-1", { fields: { supplier_name: "Zeta Corp" } });
    const edited = await api.searchDocuments({ q: "zeta", mode: "keyword" });
    expect(edited.items.map((item) => item.document_id)).toContain("inv-1");

    // Deleted documents disappear from results and presets
    await api.deleteDocument("sheet-1");
    const afterDelete = await api.searchDocuments({ q: "widget components supply", mode: "hybrid" });
    expect(afterDelete.total).toBe(1);
    expect(afterDelete.items.every((item) => item.document_id === "inv-1")).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// Exports, stats, system info
// ---------------------------------------------------------------------------

describe("demoApi exports, stats & system", () => {
  it("exports JSON and CSV with filters; XLSX is rejected with a clear message", async () => {
    const api = makeApi();
    const json = await api.exportDocuments({ format: "json" });
    expect(json.filename).toMatch(/^ledgerlens-export-\d{8}T\d{6}Z\.json$/);
    expect(json.blob.type).toContain("application/json");
    const payload = JSON.parse(await readBlob(json.blob)) as {
      exported_at: string;
      count: number;
      documents: Array<{ summary: DocumentSummary; extraction: Extraction | null; findings: Finding[] }>;
    };
    expect(payload.count).toBe(3);
    expect(payload.documents).toHaveLength(3);
    expect(Number.isNaN(Date.parse(payload.exported_at))).toBe(false);
    expect(new Date(payload.exported_at).toISOString()).toBe(payload.exported_at);
    const invPayload = payload.documents.find((entry) => entry.summary.id === "inv-1");
    expect(invPayload?.extraction?.data.invoice_number).toBe("INV-1001");
    expect(invPayload?.findings.map((f) => f.rule_code)).toEqual(["TOTAL_MISMATCH"]);
    expect(payload.documents.find((entry) => entry.summary.id === "fail-1")?.extraction).toBeNull();

    const filtered = JSON.parse(
      await readBlob((await api.exportDocuments({ format: "json", doc_type: "invoice" })).blob),
    ) as { count: number; documents: Array<{ summary: DocumentSummary }> };
    expect(filtered.count).toBe(1);
    expect(filtered.documents[0].summary.id).toBe("inv-1");

    const csv = await api.exportDocuments({ format: "csv" });
    expect(csv.filename).toMatch(/^ledgerlens-export-\d{8}T\d{6}Z\.csv$/);
    const lines = (await readBlob(csv.blob)).trim().split("\n");
    expect(lines[0]).toBe(
      "filename,status,doc_type,supplier,invoice_number,invoice_date,currency,subtotal,tax,total,needs_review,review_status,findings_open,created_at",
    );
    expect(lines).toHaveLength(4);
    expect(lines.some((line) => line.startsWith("inv-1.pdf,completed,invoice,Acme Supplies Ltd,INV-1001,2026-04-01,USD,100.00,20.00,150.00,true,pending,1,"))).toBe(true);
    expect(lines.some((line) => line.startsWith("sheet-1.csv,completed,spreadsheet_invoice,Beta Office Furnishings,INV-2002,2026-04-02,USD,200.00,20.00,220.00,false,auto_approved,0,"))).toBe(true);
    expect(lines.some((line) => line.startsWith("broken-scan.pdf,failed,,,,,,"))).toBe(true);

    // Plain Error (pages surface the message), not an ApiError
    const xlsxError = await api.exportDocuments({ format: "xlsx" }).catch((error: unknown) => error);
    expect(xlsxError).toBeInstanceOf(Error);
    expect(xlsxError).not.toBeInstanceOf(ApiError);
    expect((xlsxError as Error).message).toBe(
      "XLSX export is available in the live stack. Use CSV or JSON in the demo.",
    );
  });

  it("CSV quotes commas and neutralizes formula-leading strings", async () => {
    const api = makeApi();
    await api.patchExtraction("inv-1", {
      fields: { supplier_name: '=HYPERLINK("http://x","click")', invoice_number: "+1+1" },
    });
    await api.patchExtraction("sheet-1", { fields: { supplier_name: "Beta, Office" } });
    const text = await readBlob((await api.exportDocuments({ format: "csv" })).blob);
    expect(text).toContain(`"'=HYPERLINK(""http://x"",""click"")"`);
    expect(text).toContain("'+1+1");
    expect(text).toContain('"Beta, Office"');
  });

  it("CSV neutralizes formulas hidden behind leading whitespace and leading tab/CR", async () => {
    const base = makeSnapshot();
    const snapshot: DemoSnapshot = {
      ...base,
      documents: base.documents.map((doc) => {
        if (doc.id === "sheet-1") return { ...doc, filename: "  =SUM(A1).csv" };
        if (doc.id === "inv-1") return { ...doc, filename: "\t+1+1.pdf" };
        if (doc.id === "fail-1") return { ...doc, filename: "\r-2+3.pdf" };
        return doc;
      }),
    };
    const api = createDemoApiFromSnapshot(snapshot, { storage: null });
    const text = await readBlob((await api.exportDocuments({ format: "csv" })).blob);
    expect(text).toContain("'  =SUM(A1).csv");
    expect(text).toContain("'\t+1+1.pdf");
    expect(text).toContain(`"'\r-2+3.pdf"`);
  });

  it("computes the stats overview dynamically from state", async () => {
    let now = Date.parse("2026-05-01T00:00:00.000Z");
    const api = makeApi({ now: () => now });
    const stats = await api.getStatsOverview();
    expect(stats.total_documents).toBe(3);
    expect(stats.by_status).toEqual({ completed: 2, failed: 1 });
    expect(stats.by_type).toEqual({ invoice: 1, spreadsheet_invoice: 1, unknown: 1 });
    expect(stats.by_review_status).toEqual({ auto_approved: 1, pending: 2 });
    expect(stats.needs_review).toBe(1);
    expect(stats.total_pages).toBe(2);
    expect(stats.ocr_pages).toBe(0);
    expect(stats.queue_depth).toBe(0);
    expect(stats.jobs).toEqual({ succeeded: 2, failed: 1 });
    // processing_ms: 800, 1200, 1400 → p50 = 1200, p95 = 1370
    expect(stats.processing_count).toBe(3);
    expect(stats.processing_p50_ms).toBe(1200);
    expect(stats.processing_p95_ms).toBeCloseTo(1380, 5);
    expect(stats.findings_open).toBe(1);
    expect(stats.findings_by_rule).toEqual({ TOTAL_MISMATCH: 1 });
    expect(stats.findings_by_severity).toEqual({ error: 1 });
    expect(stats.top_suppliers).toEqual([
      { supplier: "Acme Supplies Ltd", documents: 1, total: 150 },
      { supplier: "Beta Office Furnishings", documents: 1, total: 220 },
    ]);
    expect(stats.daily_volume).toHaveLength(14);
    expect(stats.generated_at).toBe("2026-05-01T00:00:00.000Z");

    await api.resolveFinding("inv-1", 101, { action: "resolve", note: "done" });
    expect((await api.getStatsOverview()).findings_open).toBe(0);

    await api.uploadDocuments([makeFile("queued.pdf")]);
    const queuedStats = await api.getStatsOverview();
    expect(queuedStats.total_documents).toBe(4);
    expect(queuedStats.queue_depth).toBe(1);
    expect(queuedStats.jobs.queued).toBe(1);
    expect(queuedStats.needs_review).toBe(0); // inv-1 finding was resolved above

    now += 4000;
    const finished = await api.getStatsOverview();
    expect(finished.queue_depth).toBe(0);
    expect(finished.jobs.succeeded).toBe(3);
    expect(finished.by_status.completed).toBe(3);
  });

  it("slices the timeseries and returns system/health/ready info", async () => {
    const api = makeApi();
    const week = await api.getStatsTimeseries(7);
    expect(week.days).toBe(7);
    expect(week.points).toHaveLength(7);
    expect(week.points[0].date).toBe("2026-04-08");
    const all = await api.getStatsTimeseries(30);
    expect(all.days).toBe(14);
    expect(all.points).toHaveLength(14);
    const one = await api.getStatsTimeseries(1);
    expect(one.points.map((p) => p.date)).toEqual(["2026-04-14"]);

    const info = await api.getSystemInfo();
    expect(info.environment).toBe("demo-snapshot");
    expect(info.auth).toEqual({ enabled: false, note: "Offline demo snapshot — sign-in is local only" });
    expect(info.version).toBe("0.5.0-demo");
    expect(info.upload_limits.max_files_per_request).toBe(20);
    expect(await api.health()).toEqual({ status: "ok", service: "ledgerlens", version: "0.5.0-demo" });
    expect(await api.ready()).toEqual({ status: "ready", checks: { database: true } });
  });
});

// ---------------------------------------------------------------------------
// createDemoApi(): lazy snapshot.json loader (VITE_DEMO entry point)
// ---------------------------------------------------------------------------

describe("createDemoApi snapshot loader", () => {
  it("never throws at construction and rejects lazily with a plain Error when loading fails", async () => {
    vi.resetModules();
    const fetchMock = vi.fn(async () => {
      throw new Error("offline");
    });
    vi.stubGlobal("fetch", fetchMock);
    try {
      const mod = await import("./index");
      const api = mod.createDemoApi(); // must not throw synchronously
      expect(typeof api.listDocuments).toBe("function");
      const error = await api.listDocuments().catch((err: unknown) => err);
      expect(error).toBeInstanceOf(Error);
      expect((error as Error).name).toBe("Error"); // plain Error, not ApiError
      expect((error as Error).message).toBe("Could not load the demo snapshot.");
      await expect(api.getDocument("inv-1")).rejects.toThrow("Could not load the demo snapshot.");
      expect(api.documentFileUrl("inv-1")).toBe("");
      expect(api.pageImageUrl("inv-1", 1)).toBe("");
      expect(fetchMock).toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("treats an invalid snapshot payload as a load failure", async () => {
    vi.resetModules();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ version: 2 }) })),
    );
    try {
      const mod = await import("./index");
      const api = mod.createDemoApi();
      await expect(api.health()).rejects.toThrow("Could not load the demo snapshot.");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("fetches snapshot.json once from APP_BASE and then serves data and asset URLs", async () => {
    vi.resetModules();
    const snapshot = makeSnapshot();
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => snapshot,
    }));
    vi.stubGlobal("fetch", fetchMock);
    try {
      const mod = await import("./index");
      const api = mod.createDemoApi();
      const list = await api.listDocuments();
      expect(list.total).toBe(3);
      const [url] = fetchMock.mock.calls[0] as unknown as [string];
      expect(url).toBe(`${APP_BASE}demo/snapshot.json`);
      const base = APP_BASE.endsWith("/") ? APP_BASE : `${APP_BASE}/`;
      expect(api.documentFileUrl("inv-1")).toBe(`${base}demo/files/inv-1.pdf`);
      expect(api.pageImageUrl("inv-1", 1)).toBe(`${base}demo/pages/inv-1-1.png`);
      // Subsequent calls reuse the loaded snapshot (singleton).
      expect((await api.listDocuments()).total).toBe(3);
      const search = await api.searchDocuments({ q: "widget", mode: "keyword" });
      expect(search.items.some((item) => item.document_id === "inv-1")).toBe(true);
      expect(fetchMock).toHaveBeenCalledTimes(1);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

// ---------------------------------------------------------------------------
// Persistence + reset
// ---------------------------------------------------------------------------

describe("demoApi persistence & reset", () => {
  it("persists mutations per storage key and resetDemo restores the pristine snapshot", async () => {
    const storage = memoryStorage();
    const api = makeApi({ storage });
    await api.patchExtraction("inv-1", { fields: { total: 120 } });
    await api.createReconciliation({ source_document_id: "sheet-1", target_document_id: "inv-1" });
    const stored = storage.getItem(DEMO_STATE_KEY);
    expect(stored).toBeTruthy();
    const parsed = JSON.parse(stored as string) as { version: number; documents: DocumentSummary[] };
    expect(parsed.version).toBe(1);
    expect(parsed.documents.find((doc) => doc.id === "inv-1")?.total).toBe(120);

    const reloaded = makeApi({ storage });
    const persisted = await reloaded.getDocument("inv-1");
    expect(persisted.total).toBe(120);
    expect(persisted.extraction?.version).toBe(2);
    expect(persisted.needs_review).toBe(false);
    expect((await reloaded.listReconciliations()).items[0].id).not.toBe("rec-1");

    await reloaded.resetDemo();
    expect(storage.getItem(DEMO_STATE_KEY)).toBeNull();
    const restored = await reloaded.getDocument("inv-1");
    expect(restored.total).toBe(150);
    expect(restored.extraction?.version).toBe(1);
    expect(restored.needs_review).toBe(true);
    expect(restored.review_status).toBe("pending");
    expect(restored.findings[0]).toMatchObject({ id: 101, status: "open" });
    expect((await reloaded.listReconciliations()).items[0].id).toBe("rec-1");
    expect((await reloaded.listDocuments()).total).toBe(3);
  });

  it("keeps working in memory when storage is missing, malformed or quota-limited", async () => {
    // storage null (SSR / private-mode fallback)
    const memoryOnly = makeApi({ storage: null });
    await memoryOnly.patchExtraction("inv-1", { fields: { total: 120 } });
    expect((await memoryOnly.getDocument("inv-1")).total).toBe(120);
    await memoryOnly.resetDemo();
    expect((await memoryOnly.getDocument("inv-1")).total).toBe(150);

    // corrupt persisted payload → ignored, fresh state
    const corrupt = memoryStorage();
    corrupt.setItem(DEMO_STATE_KEY, "{not json");
    const fromCorrupt = makeApi({ storage: corrupt });
    expect((await fromCorrupt.getDocument("inv-1")).total).toBe(150);

    // quota error on write → in-memory mutation still succeeds
    const failing: MemoryStorage = {
      ...memoryStorage(),
      get length() {
        return 0;
      },
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
    };
    const quotaApi = makeApi({ storage: failing });
    await quotaApi.patchExtraction("inv-1", { fields: { total: 120 } });
    expect((await quotaApi.getDocument("inv-1")).total).toBe(120);
  });
});
