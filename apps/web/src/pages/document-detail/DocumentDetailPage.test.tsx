import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ToastProvider } from "../../components/ui";
import { ApiProvider, type LedgerApi } from "../../data/DataContext";
import { ApiError } from "../../lib/api-error";
import type {
  DocumentDetail,
  DocumentHistory,
  DocumentPagesOut,
  DocumentTextOut,
  Extraction,
  Finding,
  InvoiceData,
  SystemInfo,
} from "../../types";
import DocumentDetailPage from "../DocumentDetailPage";

function makeData(overrides: Partial<InvoiceData> = {}): InvoiceData {
  return {
    document_type: "invoice",
    invoice_number: "INV-1042",
    invoice_date: "2026-03-27",
    due_date: "2026-04-26",
    supplier_name: "Acme Supply Co",
    customer_name: "Northwind Ltd",
    supplier_address: "1 Main St",
    customer_address: null,
    supplier_tax_id: null,
    customer_tax_id: null,
    currency: "USD",
    subtotal: 1000,
    tax: 80,
    total: 1080,
    line_items: [
      { description: "Widget", quantity: 2, unit_price: 500, amount: 1000, tax_rate: 8 },
    ],
    ...overrides,
  };
}

function makeExtraction(overrides: Partial<Extraction> = {}): Extraction {
  return {
    version: 1,
    origin: "llm",
    provider: "heuristic",
    model: "rules-v1",
    prompt_version: null,
    runtime_ms: 420,
    raw_response_digest: "abcdef0123456789",
    data: makeData(),
    confidence: {
      invoice_number: 0.98,
      supplier_name: 0.95,
      total: 0.61,
    },
    evidence: {
      total: [{ page: 2, bbox: [0.1, 0.8, 0.4, 0.9], snippet: "Total 1,080.00", source: "text_layer" }],
      supplier_name: [{ page: 1, bbox: [0.05, 0.04, 0.5, 0.1], snippet: "Acme Supply Co", source: "text_layer" }],
    },
    line_item_confidence: [{ description: 0.9, quantity: 0.9, unit_price: 0.9, amount: 0.9 }],
    warnings: null,
    created_at: "2026-03-27T10:00:00Z",
    ...overrides,
  };
}

function makeFinding(overrides: Partial<Finding> = {}): Finding {
  return {
    id: 7,
    rule_code: "TOTAL_MISMATCH",
    severity: "error",
    field: "total",
    message: "Line items add up to 1,000.00 but the total says 1,080.00.",
    expected: "1000.00",
    actual: "1080.00",
    status: "open",
    record_index: 0,
    blocks_auto_approval: true,
    resolution_note: null,
    resolved_by: null,
    resolved_at: null,
    extraction_version: 1,
    detail: null,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

function makeDetail(overrides: Partial<DocumentDetail> = {}): DocumentDetail {
  const extraction = overrides.extraction ?? makeExtraction();
  const findings = overrides.findings ?? [makeFinding()];
  return {
    id: "doc-1",
    filename: "acme-invoice.png",
    original_filename: "acme-invoice.png",
    extension: "png",
    mime_type: "image/png",
    size_bytes: 1024,
    page_count: 2,
    sheet_count: null,
    batch_id: null,
    uploaded_by: "user",
    language: "en",
    status: "completed",
    stage: "completed",
    progress: 100,
    doc_type: "invoice",
    needs_review: true,
    review_status: "pending",
    has_text_layer: true,
    ocr_used: false,
    ocr_pages: null,
    quality_score: 0.94,
    is_near_duplicate: false,
    duplicate_of: null,
    error_code: null,
    error_message: null,
    processing_ms: 1200,
    created_at: "2026-03-27T10:00:00Z",
    completed_at: "2026-03-27T10:00:02Z",
    invoice_number: "INV-1042",
    supplier_name: "Acme Supply Co",
    invoice_date: "2026-03-27",
    currency: "USD",
    total: 1080,
    extraction,
    findings,
    records: [{ record_index: 0, extraction, findings }],
    ...overrides,
  };
}

const PAGES: DocumentPagesOut = {
  document_id: "doc-1",
  pages: [
    { page_no: 1, width: 800, height: 1000, source: "text_layer", char_count: 100, mean_conf: null, quality: {}, blocks_count: 4, has_image: true },
    { page_no: 2, width: 800, height: 1000, source: "ocr", char_count: 50, mean_conf: 0.94, quality: {}, blocks_count: 3, has_image: true },
  ],
};

const SYSTEM_INFO = {
  validation_thresholds: { abs_tol: 0.01, rel_tol: 0.01, low_confidence: 0.8, low_ocr_quality: 0.5, low_ocr_mean_conf: 0.6 },
} as unknown as SystemInfo;

const HISTORY: DocumentHistory = {
  document_id: "doc-1",
  versions: [
    {
      version: 1,
      origin: "llm",
      provider: "heuristic",
      model: "rules-v1",
      prompt_version: null,
      runtime_ms: 420,
      raw_response_digest: "abcdef0123456789",
      is_current: true,
      created_at: "2026-03-27T10:00:00Z",
      created_by: "system",
      data: null,
      confidence: null,
    },
  ],
  events: [
    { id: 2, at: "2026-03-27T10:00:05Z", actor: "user", event_type: "finding.resolved", detail: { finding_id: 7 } },
    { id: 1, at: "2026-03-27T10:00:00Z", actor: "system", event_type: "document.uploaded", detail: {} },
  ],
  findings: [],
};

const TEXT: DocumentTextOut = {
  document_id: "doc-1",
  page_count: 2,
  char_count: 12,
  text: "hello\n\nworld",
  pages: [
    { page_no: 1, source: "text_layer", text: "hello", char_count: 5 },
    { page_no: 2, source: "ocr", text: "world", char_count: 5 },
  ],
};

function makeApi(overrides: Partial<LedgerApi> = {}): LedgerApi {
  const detail = makeDetail();
  const base = {
    getDocument: vi.fn().mockResolvedValue(detail),
    getDocumentPages: vi.fn().mockResolvedValue(PAGES),
    getDocumentHistory: vi.fn().mockResolvedValue(HISTORY),
    getDocumentText: vi.fn().mockResolvedValue(TEXT),
    getSystemInfo: vi.fn().mockResolvedValue(SYSTEM_INFO),
    approveDocument: vi.fn().mockResolvedValue({ document_id: "doc-1", review_status: "approved", needs_review: false }),
    patchExtraction: vi.fn().mockResolvedValue(detail),
    resolveFinding: vi.fn().mockResolvedValue(makeFinding({ status: "resolved", resolution_note: "Fixed" })),
    reprocessDocument: vi.fn().mockResolvedValue({ document_id: "doc-1", job_id: "job-1", status: "queued" }),
    deleteDocument: vi.fn().mockResolvedValue(undefined),
    getDocumentStatus: vi.fn().mockResolvedValue({
      id: "doc-1", status: "completed", stage: "completed", progress: 100,
      needs_review: true, review_status: "pending", error_code: null, error_message: null,
      updated_at: "2026-03-27T10:00:00Z",
    }),
    documentFileUrl: vi.fn((docId: string) => `/api/v1/documents/${docId}/file`),
    pageImageUrl: vi.fn((docId: string, pageNo: number) => `/api/v1/documents/${docId}/pages/${pageNo}/image`),
    resolveAsset: vi.fn((url: string) => Promise.resolve(url)),
    ...overrides,
  };
  return base as unknown as LedgerApi;
}

function renderPage(api: LedgerApi, initialEntry = "/documents/doc-1") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const user = userEvent.setup();
  const utils = render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <ApiProvider api={api}>
          <MemoryRouter initialEntries={[initialEntry]}>
            <Routes>
              <Route path="/documents/:documentId" element={<DocumentDetailPage />} />
              <Route path="/documents" element={<div>Documents list</div>} />
            </Routes>
          </MemoryRouter>
        </ApiProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { user, queryClient, ...utils };
}

describe("DocumentDetailPage", () => {
  it("renders the human identity, badges, viewer and extraction fields", async () => {
    const api = makeApi();
    renderPage(api);

    expect(await screen.findByRole("heading", { level: 1, name: "Acme Supply Co · INV-1042" })).toBeInTheDocument();
    expect(screen.getByTestId("document-detail-page")).toBeInTheDocument();
    expect(screen.getByText("Needs review")).toBeInTheDocument();
    expect(screen.getByTestId("document-viewer")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("viewer-page-label")).toHaveTextContent("Page 1 of 2"));
    expect(screen.getByText("Text layer")).toBeInTheDocument();
    expect(screen.getByTestId("field-total")).toBeInTheDocument();
    expect(screen.getByTestId("source-total")).toHaveTextContent("Source: page 2");
    expect(screen.getByTestId("approve-document")).toBeInTheDocument();
    expect(screen.getByTestId("approve-document")).toHaveAttribute(
      "aria-describedby",
      "approve-blocking-hint",
    );
    const blockingHint = document.getElementById("approve-blocking-hint");
    expect(blockingHint).not.toBeNull();
    expect(blockingHint).toHaveTextContent("1 finding needs confirmation before you can approve.");
    // Completed + pending checks is not a failure: the banner says so before the actions.
    const banner = screen.getByTestId("extraction-complete-banner");
    expect(banner).toHaveAttribute("role", "status");
    expect(banner).toHaveTextContent("Extraction completed");
    expect(banner).toHaveTextContent(
      "1 validation check needs your confirmation before this invoice can be approved.",
    );
    expect(banner).toHaveTextContent("This is not a processing failure");
    expect(banner).toHaveTextContent("resolve or ignore each check to approve");
    expect(screen.getByText("Needs review")).toBeInTheDocument();
    expect(screen.getByTestId("delete-document")).toBeInTheDocument();
    // Tabs get E2E testids via effect on the shared Tabs primitive.
    await waitFor(() => expect(screen.getByTestId("detail-tab-extraction")).toBeInTheDocument());
    expect(screen.getByTestId("detail-tab-findings")).toHaveTextContent("1");
  });

  it("clicking Source: page N jumps the viewer to that page and draws the bbox overlay", async () => {
    const api = makeApi();
    const { user } = renderPage(api);

    const sourceButton = await screen.findByTestId("source-total");
    await user.click(sourceButton);

    await waitFor(() =>
      expect(screen.getByTestId("viewer-page-label")).toHaveTextContent("Page 2 of 2"),
    );
    const overlay = await screen.findByTestId("bbox-overlay");
    expect(within(overlay).getAllByTestId("bbox-box")).toHaveLength(1);
    expect(screen.getByText(/Source region for/)).toHaveTextContent("Source region for Total (incl. tax) — page 2");
    expect(screen.getByTestId("viewer-page-label")).toBeInTheDocument();
  });

  it("honours deep links for page and tab", async () => {
    const api = makeApi();
    renderPage(api, "/documents/doc-1?page=2&tab=text");

    expect(await screen.findByTestId("raw-text-panel")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("viewer-page-label")).toHaveTextContent("Page 2 of 2"));
    expect(screen.getByText("Page 1")).toBeInTheDocument();
    expect(screen.getByText("hello")).toBeInTheDocument();
    expect(api.getDocumentText).toHaveBeenCalledWith("doc-1");
  });

  it("saves a scalar correction with record_index and shows a success toast", async () => {
    const updated = makeDetail({
      extraction: makeExtraction({ version: 2, data: makeData({ total: 1210.5 }) }),
      total: 1210.5,
    });
    const patchExtraction = vi.fn().mockResolvedValue(updated);
    const api = makeApi({ patchExtraction });
    const { user } = renderPage(api);

    const totalInput = await screen.findByLabelText("Total (incl. tax)");
    await user.clear(totalInput);
    await user.type(totalInput, "1210.50");
    await user.type(screen.getByTestId("save-reason"), "Corrected total");
    expect(screen.getByTestId("discard-changes")).toBeInTheDocument();

    await user.click(screen.getByTestId("save-correction"));

    await waitFor(() => expect(patchExtraction).toHaveBeenCalledTimes(1));
    expect(patchExtraction).toHaveBeenCalledWith("doc-1", {
      record_index: 0,
      fields: { total: 1210.5 },
      reason: "Corrected total",
    });
    expect(await screen.findByText("Correction saved")).toBeInTheDocument();
  });

  it("keeps user input and shows errors when a field is invalid", async () => {
    const api = makeApi();
    const { user } = renderPage(api);

    const totalInput = await screen.findByLabelText("Total (incl. tax)");
    await user.clear(totalInput);
    await user.type(totalInput, "12abc");
    await user.click(screen.getByTestId("save-correction"));

    expect(await screen.findByText("There is a problem")).toBeInTheDocument();
    expect(screen.getByLabelText("Total (incl. tax)")).toHaveValue("12abc");
    expect(api.patchExtraction).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Total (incl. tax)")).toHaveAttribute("aria-invalid", "true");
  });

  it("approve with OPEN_FINDINGS shows the API message and switches to the findings tab", async () => {
    const api = makeApi({
      approveDocument: vi.fn().mockRejectedValue(
        new ApiError("Document has 1 open blocking finding(s); resolve or ignore them first", {
          status: 409,
          code: "OPEN_FINDINGS",
        }),
      ),
    });
    const { user } = renderPage(api);

    await user.click(await screen.findByTestId("approve-document"));

    expect(
      await screen.findByText("Document has 1 open blocking finding(s); resolve or ignore them first"),
    ).toBeInTheDocument();
    expect(await screen.findByTestId("findings-panel")).toBeInTheDocument();
    expect(screen.getByTestId("finding-row")).toHaveAttribute("data-rule-code", "TOTAL_MISMATCH");
    expect(screen.getByTestId("resolve-finding-7")).toBeInTheDocument();
    expect(screen.getByTestId("ignore-finding-7")).toBeInTheDocument();
  });

  it("requires a note before resolving a finding, then calls the API", async () => {
    const resolveFinding = vi.fn().mockResolvedValue(makeFinding({ status: "resolved", resolution_note: "Checked page 2" }));
    const api = makeApi({ resolveFinding });
    const { user } = renderPage(api, "/documents/doc-1?tab=findings");

    await user.click(await screen.findByTestId("resolve-finding-7"));
    // Findings are framed as validation checks on the extracted data, not errors.
    const context = screen.getByTestId("findings-context");
    expect(context).toHaveTextContent("Validation checks on the extracted data");
    expect(context).toHaveTextContent("extraction succeeded, so an open finding is not a processing error");
    expect(screen.getByTestId("finding-row")).toHaveTextContent("Needs confirmation to approve");
    const dialog = await screen.findByRole("dialog", { name: "Resolve finding" });
    await user.click(within(dialog).getByTestId("finding-submit"));
    expect(await within(dialog).findByText("Add a note explaining this decision.")).toBeInTheDocument();
    expect(resolveFinding).not.toHaveBeenCalled();

    await user.type(within(dialog).getByTestId("finding-note"), "Checked page 2");
    await user.click(within(dialog).getByTestId("finding-submit"));

    await waitFor(() => expect(resolveFinding).toHaveBeenCalledTimes(1));
    expect(resolveFinding).toHaveBeenCalledWith("doc-1", 7, { action: "resolve", note: "Checked page 2" });
    expect(await screen.findByText("Finding resolved")).toBeInTheDocument();
  });

  it("switches records for multi-record spreadsheets and sends the selected record_index", async () => {
    const record1Extraction = makeExtraction({
      version: 1,
      data: makeData({ supplier_name: "Beta Foods", invoice_number: "B-9", total: 500 }),
    });
    const record0Extraction = makeExtraction();
    const detail = makeDetail({
      filename: "batch.xlsx",
      extension: "xlsx",
      page_count: null,
      sheet_count: 2,
      records: [
        { record_index: 0, extraction: record0Extraction, findings: [makeFinding()] },
        { record_index: 1, extraction: record1Extraction, findings: [] },
      ],
    });
    const patchExtraction = vi.fn().mockResolvedValue(detail);
    const api = makeApi({
      getDocument: vi.fn().mockResolvedValue(detail),
      patchExtraction,
    });
    const { user } = renderPage(api);

    expect(await screen.findByText("Spreadsheets have no page preview. Use the Extraction and Raw text tabs.")).toBeInTheDocument();
    const selector = await screen.findByTestId("record-selector");
    expect(within(selector).getByRole("option", { name: "Record 1 — Acme Supply Co" })).toBeInTheDocument();
    expect(within(selector).getByRole("option", { name: "Record 2 — Beta Foods" })).toBeInTheDocument();

    await user.selectOptions(selector, "1");
    await waitFor(() => expect(screen.getByDisplayValue("Beta Foods")).toBeInTheDocument());

    const totalInput = screen.getByLabelText("Total (incl. tax)");
    await user.clear(totalInput);
    await user.type(totalInput, "510");
    await user.click(screen.getByTestId("save-correction"));
    await waitFor(() => expect(patchExtraction).toHaveBeenCalledTimes(1));
    expect(patchExtraction).toHaveBeenCalledWith("doc-1", { record_index: 1, fields: { total: 510 } });
  });

  it("shows a processing panel while the document is being processed", async () => {
    const detail = makeDetail({ status: "processing", stage: "extracting_text", progress: 42, review_status: "pending" });
    const api = makeApi({
      getDocument: vi.fn().mockResolvedValue(detail),
      getDocumentStatus: vi.fn().mockResolvedValue({
        id: "doc-1", status: "processing", stage: "extracting_fields", progress: 60,
        needs_review: false, review_status: "pending", error_code: null, error_message: null,
        updated_at: "2026-03-27T10:00:00Z",
      }),
    });
    renderPage(api);

    const panel = await screen.findByTestId("document-detail-processing");
    expect(panel).toHaveTextContent("Extracting text");
    expect(within(panel).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "42");
    expect(within(panel).getByText("Extracting fields")).toBeInTheDocument();
  });

  it("shows the failed panel with error code and hint", async () => {
    const detail = makeDetail({
      status: "failed",
      stage: "failed",
      error_code: "OCR_FAILED",
      error_message: "Couldn't read the scanned pages.",
      needs_review: false,
    });
    const api = makeApi({ getDocument: vi.fn().mockResolvedValue(detail) });
    renderPage(api);

    const panel = await screen.findByTestId("document-detail-failed");
    expect(panel).toHaveTextContent("OCR_FAILED");
    expect(panel).toHaveTextContent("Couldn't read the scanned pages.");
    expect(panel).toHaveTextContent("Reprocess the document to try again.");
    expect(within(panel).getByTestId("reprocess-document")).toBeInTheDocument();
    expect(within(panel).getByTestId("delete-document")).toBeInTheDocument();
    // Hard failures stay in the failure panel; the "not a processing failure" banner never shows.
    expect(screen.queryByTestId("extraction-complete-banner")).not.toBeInTheDocument();
  });

  it("omits the banner and shows the all-checks-passed state when nothing is open", async () => {
    const detail = makeDetail({
      findings: [],
      records: [{ record_index: 0, extraction: makeExtraction(), findings: [] }],
      needs_review: false,
      review_status: "approved",
    });
    const api = makeApi({ getDocument: vi.fn().mockResolvedValue(detail) });
    renderPage(api, "/documents/doc-1?tab=findings");

    expect(await screen.findByTestId("findings-panel")).toBeInTheDocument();
    expect(screen.getByText("No findings")).toBeInTheDocument();
    expect(screen.getByText("All validation checks passed for this record.")).toBeInTheDocument();
    expect(screen.queryByTestId("findings-context")).not.toBeInTheDocument();
    expect(screen.queryByTestId("extraction-complete-banner")).not.toBeInTheDocument();
    expect(document.getElementById("approve-blocking-hint")).toBeNull();
  });

  it("refreshes the mounted history tab after approving an invoice", async () => {
    const approvedHistory: DocumentHistory = {
      ...HISTORY,
      events: [
        {
          id: 3,
          at: "2026-03-27T10:01:00Z",
          actor: "user",
          event_type: "document.approved",
          detail: { review_status: "approved" },
        },
        ...HISTORY.events,
      ],
    };
    const getDocumentHistory = vi
      .fn()
      .mockResolvedValueOnce(HISTORY)
      .mockResolvedValue(approvedHistory);
    const api = makeApi({ getDocumentHistory });
    const { user } = renderPage(api, "/documents/doc-1?tab=history");

    const panel = await screen.findByTestId("history-panel");
    expect(panel).toHaveTextContent("finding.resolved");
    expect(panel).not.toHaveTextContent("document.approved");
    expect(getDocumentHistory).toHaveBeenCalledTimes(1);

    await user.click(screen.getByTestId("approve-document"));
    await waitFor(() => expect(api.approveDocument).toHaveBeenCalledWith("doc-1"));
    await waitFor(() =>
      expect(screen.getByTestId("history-panel")).toHaveTextContent("document.approved"),
    );
    expect(getDocumentHistory).toHaveBeenCalledTimes(2);
  });

  it("refreshes the mounted history tab after reprocessing a document", async () => {
    const reprocessHistory: DocumentHistory = {
      ...HISTORY,
      events: [
        {
          id: 3,
          at: "2026-03-27T10:01:00Z",
          actor: "user",
          event_type: "document.reprocess_requested",
          detail: { job_id: "job-1" },
        },
        ...HISTORY.events,
      ],
    };
    const getDocumentHistory = vi
      .fn()
      .mockResolvedValueOnce(HISTORY)
      .mockResolvedValue(reprocessHistory);
    const reprocessDocument = vi
      .fn()
      .mockResolvedValue({ document_id: "doc-1", job_id: "job-1", status: "queued" });
    const api = makeApi({ getDocumentHistory, reprocessDocument });
    const { user } = renderPage(api, "/documents/doc-1?tab=history");

    await screen.findByTestId("history-panel");
    expect(getDocumentHistory).toHaveBeenCalledTimes(1);

    await user.click(screen.getByTestId("reprocess-document"));
    const dialog = await screen.findByRole("dialog", { name: "Reprocess document?" });
    await user.click(within(dialog).getByRole("button", { name: "Reprocess document" }));

    await waitFor(() => expect(reprocessDocument).toHaveBeenCalledWith("doc-1"));
    await waitFor(() =>
      expect(screen.getByTestId("history-panel")).toHaveTextContent(
        "document.reprocess_requested",
      ),
    );
    expect(getDocumentHistory).toHaveBeenCalledTimes(2);
  });

  it("renders a not-found state on 404 with a link back to documents", async () => {
    const api = makeApi({
      getDocument: vi.fn().mockRejectedValue(new ApiError("Document not found", { status: 404, code: "NOT_FOUND" })),
    });
    renderPage(api, "/documents/missing");

    expect(await screen.findByText("Document not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to documents/i })).toHaveAttribute("href", "/documents");
  });
});
