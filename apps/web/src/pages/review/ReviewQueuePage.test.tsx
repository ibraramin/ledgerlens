import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ApiProvider, type LedgerApi } from "../../data/DataContext";
import { ToastProvider } from "../../components/ui";
import { ApiError } from "../../lib/api-error";
import type {
  DocumentDetail,
  DocumentList,
  DocumentListParams,
  DocumentPagesOut,
  DocumentSummary,
  Finding,
} from "../../types";
import ReviewQueuePage from "../ReviewQueuePage";

function makeDoc(index: number, overrides: Partial<DocumentSummary> = {}): DocumentSummary {
  return {
    id: `doc-${index}`,
    filename: `invoice-${index}.pdf`,
    original_filename: `invoice-${index}.pdf`,
    extension: "pdf",
    mime_type: "application/pdf",
    size_bytes: 1200,
    page_count: 1,
    sheet_count: null,
    batch_id: null,
    uploaded_by: null,
    language: "en",
    status: "completed",
    stage: "done",
    progress: 100,
    doc_type: "invoice",
    needs_review: true,
    review_status: "pending",
    has_text_layer: true,
    ocr_used: false,
    ocr_pages: null,
    quality_score: null,
    is_near_duplicate: false,
    duplicate_of: null,
    error_code: null,
    error_message: null,
    processing_ms: 800,
    created_at: `2026-03-2${index}T09:00:00Z`,
    completed_at: `2026-03-2${index}T09:01:00Z`,
    invoice_number: `INV-${1000 + index}`,
    supplier_name: `Supplier ${index}`,
    invoice_date: "2026-03-20",
    currency: "USD",
    total: 1200 + index,
    ...overrides,
  };
}

function makeFinding(overrides: Partial<Finding> = {}): Finding {
  return {
    id: 1,
    rule_code: "TOTAL_MISMATCH",
    severity: "error",
    field: "total",
    message: "Total is 1,201.00 USD, but Subtotal plus Tax is 1,210.00 USD.",
    expected: "1,201.00 USD",
    actual: "1,210.00 USD",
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

function makeDetail(doc: DocumentSummary, findings: Finding[] = []): DocumentDetail {
  return {
    ...doc,
    extraction: {
      version: 1,
      origin: "llm",
      provider: "local",
      model: "test-model",
      prompt_version: "v1",
      runtime_ms: 120,
      raw_response_digest: null,
      data: {
        document_type: "invoice",
        invoice_number: doc.invoice_number,
        invoice_date: doc.invoice_date,
        due_date: null,
        supplier_name: doc.supplier_name,
        customer_name: null,
        supplier_address: null,
        customer_address: null,
        supplier_tax_id: null,
        customer_tax_id: null,
        currency: doc.currency,
        subtotal: 1000,
        tax: 200,
        total: doc.total,
        line_items: [],
      },
      confidence: {
        supplier_name: 0.96,
        invoice_number: 0.92,
        invoice_date: 0.9,
        total: 0.61,
      },
      evidence: {},
      line_item_confidence: null,
      warnings: null,
      created_at: "2026-03-27T09:01:00Z",
    },
    findings,
    records: [],
  };
}

interface ReviewMock {
  api: LedgerApi;
  listDocuments: ReturnType<typeof vi.fn>;
  getDocument: ReturnType<typeof vi.fn>;
  getDocumentPages: ReturnType<typeof vi.fn>;
  pageImageUrl: ReturnType<typeof vi.fn>;
  approveDocument: ReturnType<typeof vi.fn>;
  queue: DocumentSummary[];
}

function makePages(id: string, hasImage = true, count = 2): DocumentPagesOut {
  return {
    document_id: id,
    pages: Array.from({ length: count }, (_, index) => ({
      page_no: index + 1,
      width: 800,
      height: 1000,
      source: "text_layer",
      char_count: 100,
      mean_conf: null,
      quality: {},
      blocks_count: 4,
      has_image: hasImage,
    })),
  };
}

function createReviewApi(
  docs: DocumentSummary[],
  details: Record<string, DocumentDetail>,
  options?: { approveError?: unknown; pages?: Record<string, DocumentPagesOut> },
): ReviewMock {
  const queue = [...docs];
  const listDocuments = vi.fn(async (params: DocumentListParams = {}): Promise<DocumentList> => {
    const matching = queue.filter((doc) => !params.doc_type || doc.doc_type === params.doc_type);
    const limit = params.limit ?? 20;
    const offset = params.offset ?? 0;
    return { items: matching.slice(offset, offset + limit), total: matching.length, limit, offset };
  });
  const getDocument = vi.fn(async (id: string): Promise<DocumentDetail> => {
    const detail = details[id];
    if (!detail) throw new ApiError("Document not found", { status: 404, code: "NOT_FOUND" });
    return detail;
  });
  const getDocumentPages = vi.fn(async (id: string): Promise<DocumentPagesOut> => {
    return options?.pages?.[id] ?? makePages(id);
  });
  const pageImageUrl = vi.fn(
    (id: string, pageNo: number) => `/api/v1/documents/${id}/pages/${pageNo}/image`,
  );
  const approveDocument = vi.fn(async (id: string) => {
    if (options?.approveError) throw options.approveError;
    const index = queue.findIndex((doc) => doc.id === id);
    if (index >= 0) queue.splice(index, 1);
    return { document_id: id, review_status: "approved", needs_review: false };
  });
  const resolveAsset = vi.fn((url: string) => Promise.resolve(url));
  const api = {
    listDocuments,
    getDocument,
    getDocumentPages,
    pageImageUrl,
    resolveAsset,
    approveDocument,
  } as unknown as LedgerApi;
  return { api, listDocuments, getDocument, getDocumentPages, pageImageUrl, approveDocument, queue };
}

function renderReview(api: LedgerApi) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <ApiProvider api={api}>
          <MemoryRouter initialEntries={["/review"]}>
            <Routes>
              <Route path="/review" element={<ReviewQueuePage />} />
              <Route
                path="/documents/:documentId"
                element={<div data-testid="detail-stub">detail page</div>}
              />
              <Route path="/documents" element={<div data-testid="documents-stub">list</div>} />
              <Route path="/upload" element={<div data-testid="upload-stub">upload</div>} />
            </Routes>
          </MemoryRouter>
        </ApiProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

function setupTwoDocs(overrides?: { approveError?: unknown }) {
  const doc1 = makeDoc(1, { supplier_name: "Acme Supplies", invoice_number: "INV-1042", total: 1201 });
  const doc2 = makeDoc(2, {
    supplier_name: "Globex",
    invoice_number: "INV-2001",
    total: 250,
    is_near_duplicate: true,
  });
  const findings1 = [
    makeFinding({ id: 1, rule_code: "TOTAL_MISMATCH" }),
    makeFinding({ id: 2, severity: "warning", blocks_auto_approval: false, rule_code: "LINE_ITEM_MATH", message: "Line total doesn't match." }),
  ];
  const details = {
    "doc-1": makeDetail(doc1, findings1),
    "doc-2": makeDetail(doc2, []),
  };
  const mock = createReviewApi([doc1, doc2], details, overrides);
  return { mock, doc1, doc2 };
}

describe("ReviewQueuePage", () => {
  it("loads the queue oldest first, previews the selected row, and switches on click", async () => {
    const { mock, doc1, doc2 } = setupTwoDocs();
    renderReview(mock.api);

    const rows = await screen.findAllByTestId("review-row");
    expect(rows).toHaveLength(2);
    expect(mock.listDocuments).toHaveBeenCalledWith({
      status: "completed",
      needs_review: true,
      limit: 100,
      sort: "created_at",
      order: "asc",
    });
    expect(screen.getByTestId("review-queue-page")).toBeInTheDocument();
    expect(rows[0]).toHaveAttribute("aria-selected", "true");
    expect(rows[1]).toHaveAttribute("aria-selected", "false");
    expect(rows[0]).toHaveAttribute("tabindex", "0");
    expect(rows[1]).toHaveAttribute("tabindex", "-1");
    expect(screen.getByTestId("review-list")).toHaveAttribute("role", "listbox");
    expect(screen.getByTestId("review-progress")).toHaveTextContent("1 of 2");

    const preview = screen.getByTestId("review-preview");
    await waitFor(() =>
      expect(within(preview).getByRole("heading", { level: 2, name: "Acme Supplies" })).toBeInTheDocument(),
    );
    expect(within(preview).getAllByText("Acme Supplies").length).toBeGreaterThanOrEqual(1);
    expect(within(preview).getByText("INV-1042")).toBeInTheDocument();
    expect(within(preview).getByText("Total doesn't add up")).toBeInTheDocument();
    expect(
      within(preview).getByText("Total is 1,201.00 USD, but Subtotal plus Tax is 1,210.00 USD."),
    ).toBeInTheDocument();
    expect(within(preview).getAllByText("Expected: 1,201.00 USD").length).toBeGreaterThanOrEqual(1);
    expect(within(preview).getAllByText("Actual: 1,210.00 USD").length).toBeGreaterThanOrEqual(1);
    expect(within(preview).getByText("61% · Check this")).toBeInTheDocument();
    expect(within(preview).getAllByText("92% · High confidence").length).toBeGreaterThan(0);
    // Source preview thumbnail plus caption for image-backed documents.
    const previewImg = await within(preview).findByTestId("review-source-preview");
    expect(previewImg).toHaveAttribute("src", `/api/v1/documents/${doc1.id}/pages/1/image`);
    expect(previewImg).toHaveAttribute("alt", `Page 1 of ${doc1.filename}`);
    expect(within(preview).getByText("Page 1 of 2 · source preview")).toBeInTheDocument();
    expect(mock.getDocumentPages).toHaveBeenCalledWith(doc1.id);
    // Blocking findings explain why approval is waiting via aria-describedby.
    expect(document.getElementById("review-findings-heading")).toHaveTextContent("Findings to confirm");
    expect(within(preview).getByTestId("review-findings-context")).toHaveTextContent(
      "Validation checks on the extracted data — extraction finished, so these are not processing errors.",
    );
    expect(within(preview).getByText("Needs confirmation to approve")).toBeInTheDocument();
    const blockedHint = document.getElementById("review-blocked-hint");
    expect(blockedHint).not.toBeNull();
    expect(blockedHint).toHaveTextContent(
      "1 finding needs confirmation before you can approve — resolve or ignore it above.",
    );
    expect(within(preview).getByTestId("review-approve")).toHaveAttribute(
      "aria-describedby",
      "review-blocked-hint",
    );
    // Hands off to the dedicated document page for edits.
    expect(within(preview).getByTestId("review-open-detail")).toHaveAttribute(
      "href",
      `/documents/${doc1.id}`,
    );

    fireEvent.click(rows[1]);
    await waitFor(() => expect(rows[1]).toHaveAttribute("aria-selected", "true"));
    await waitFor(() => expect(mock.getDocument).toHaveBeenCalledWith(doc2.id));
    await waitFor(() =>
      expect(within(preview).getByRole("heading", { level: 2, name: "Globex" })).toBeInTheDocument(),
    );
    expect(within(preview).getByText("Possible duplicate")).toBeInTheDocument();
    expect(mock.getDocument).toHaveBeenCalledWith(doc1.id);
  });

  it("navigates with j/k, opens with Enter, opens shortcuts with ?, and ignores form controls", async () => {
    const { mock } = setupTwoDocs();
    renderReview(mock.api);
    const rows = await screen.findAllByTestId("review-row");
    await waitFor(() => expect(rows[0]).toHaveAttribute("aria-selected", "true"));

    (rows[0] as HTMLElement).focus();
    fireEvent.keyDown(rows[0], { key: "j" });
    await waitFor(() => expect(rows[1]).toHaveAttribute("aria-selected", "true"));
    await waitFor(() => expect(document.activeElement).toBe(rows[1]));

    fireEvent.keyDown(rows[1], { key: "k" });
    await waitFor(() => expect(rows[0]).toHaveAttribute("aria-selected", "true"));
    await waitFor(() => expect(document.activeElement).toBe(rows[0]));

    // Shortcuts never fire from a form control.
    fireEvent.keyDown(screen.getByTestId("review-filter-doc-type"), { key: "a" });
    expect(mock.approveDocument).not.toHaveBeenCalled();

    fireEvent.keyDown(rows[0], { key: "?" });
    expect(await screen.findByTestId("review-shortcuts-help")).toBeInTheDocument();
    expect(screen.getByText("Shortcuts work while the queue is focused.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() =>
      expect(screen.queryByTestId("review-shortcuts-help")).not.toBeInTheDocument(),
    );

    // The help button opens the same dialog.
    fireEvent.click(screen.getByTestId("review-shortcuts"));
    expect(await screen.findByTestId("review-shortcuts-help")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    fireEvent.keyDown(rows[0], { key: "Enter" });
    expect(await screen.findByTestId("detail-stub")).toBeInTheDocument();
  });

  it("approves with the primary button, removes the row and selects the next one", async () => {
    const { mock, doc1, doc2 } = setupTwoDocs();
    renderReview(mock.api);
    await screen.findAllByTestId("review-row");
    await waitFor(() => expect(screen.getByTestId("review-approve")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("review-approve"));
    await waitFor(() => expect(mock.approveDocument).toHaveBeenCalledWith(doc1.id));
    expect(await screen.findByText("Invoice approved")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByTestId("review-row")).toHaveLength(1));
    const remaining = screen.getAllByTestId("review-row")[0];
    expect(remaining).toHaveAttribute("data-document-id", doc2.id);
    await waitFor(() => expect(remaining).toHaveAttribute("aria-selected", "true"));
  });

  it("approves the focused row with the a shortcut", async () => {
    const { mock, doc1 } = setupTwoDocs();
    renderReview(mock.api);
    const rows = await screen.findAllByTestId("review-row");
    await waitFor(() => expect(rows[0]).toHaveAttribute("aria-selected", "true"));

    fireEvent.keyDown(rows[0], { key: "a" });
    await waitFor(() => expect(mock.approveDocument).toHaveBeenCalledWith(doc1.id));
    expect(await screen.findByText("Invoice approved")).toBeInTheDocument();
  });

  it("keeps the row and explains the 409 blocking-findings error on approve", async () => {
    const error = new ApiError("Resolve or ignore the open blocking findings first.", {
      status: 409,
      code: "OPEN_FINDINGS",
    });
    const doc1 = makeDoc(1, { supplier_name: "Acme Supplies" });
    const doc2 = makeDoc(2, { supplier_name: "Globex" });
    // Non-blocking finding so the preview hint doesn't duplicate the toast text.
    const details = {
      "doc-1": makeDetail(doc1, [makeFinding({ blocks_auto_approval: false })]),
      "doc-2": makeDetail(doc2, []),
    };
    const mock = createReviewApi([doc1, doc2], details, { approveError: error });
    renderReview(mock.api);
    await screen.findAllByTestId("review-row");
    await waitFor(() => expect(screen.getByTestId("review-approve")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("review-approve"));
    expect(await screen.findByText("Findings need confirmation before approval")).toBeInTheDocument();
    expect(
      screen.getByText("Resolve or ignore the open findings first."),
    ).toBeInTheDocument();
    expect(screen.getAllByTestId("review-row")).toHaveLength(2);
    expect(screen.getAllByTestId("review-row")[0]).toHaveAttribute("aria-selected", "true");
  });

  it("shows the empty state when nothing needs review", async () => {
    const mock = createReviewApi([], {});
    renderReview(mock.api);
    expect(await screen.findByTestId("review-empty")).toBeInTheDocument();
    expect(screen.getByText("Nothing needs review")).toBeInTheDocument();
    expect(
      screen.getByText("Completed documents that pass validation are auto-approved."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View all documents" })).toHaveAttribute(
      "href",
      "/documents",
    );
    expect(screen.getByRole("link", { name: "Upload documents" })).toHaveAttribute("href", "/upload");
  });

  it("filters the queue by document type", async () => {
    const { mock } = setupTwoDocs();
    renderReview(mock.api);
    await screen.findAllByTestId("review-row");

    fireEvent.change(screen.getByTestId("review-filter-doc-type"), {
      target: { value: "receipt" },
    });
    await waitFor(() =>
      expect(mock.listDocuments).toHaveBeenLastCalledWith(
        expect.objectContaining({
          status: "completed",
          needs_review: true,
          doc_type: "receipt",
          sort: "created_at",
          order: "asc",
        }),
      ),
    );
    expect(await screen.findByTestId("review-empty")).toBeInTheDocument();
  });

  it("shows the spreadsheet/no-image note instead of a preview thumbnail", async () => {
    const doc = makeDoc(1, {
      doc_type: "spreadsheet_invoice",
      filename: "sheet-1.xlsx",
      supplier_name: "Acme Supplies",
    });
    const mock = createReviewApi(
      [doc],
      { "doc-1": makeDetail(doc, []) },
      { pages: { "doc-1": makePages("doc-1", false, 1) } },
    );
    renderReview(mock.api);
    const preview = await screen.findByTestId("review-preview");
    expect(
      await within(preview).findByText(
        "No page preview for spreadsheets — check Line items in the document.",
      ),
    ).toBeInTheDocument();
    expect(within(preview).queryByTestId("review-source-preview")).not.toBeInTheDocument();
    expect(mock.pageImageUrl).not.toHaveBeenCalled();
  });

  it("hides the preview image and shows a muted note when it fails to load", async () => {
    const { mock } = setupTwoDocs();
    renderReview(mock.api);
    const preview = await screen.findByTestId("review-preview");
    const img = await within(preview).findByTestId("review-source-preview");
    fireEvent.error(img);
    await waitFor(() =>
      expect(within(preview).queryByTestId("review-source-preview")).not.toBeInTheDocument(),
    );
    expect(within(preview).getByText("Preview unavailable.")).toBeInTheDocument();
  });

  it("shows an error state with a working retry", async () => {
    const { mock } = setupTwoDocs();
    mock.listDocuments.mockRejectedValueOnce(new Error("The local service didn't respond."));
    renderReview(mock.api);
    expect(await screen.findByText("Couldn't load the review queue")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Try again/ }));
    expect(await screen.findAllByTestId("review-row")).toHaveLength(2);
  });
});
