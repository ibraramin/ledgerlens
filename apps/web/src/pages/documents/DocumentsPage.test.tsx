import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ApiProvider, type LedgerApi } from "../../data/DataContext";
import { ToastProvider } from "../../components/ui";
import type { DocumentList, DocumentListParams, DocumentSummary, ExportIn } from "../../types";
import DocumentsPage from "../DocumentsPage";

function makeDoc(index: number, overrides: Partial<DocumentSummary> = {}): DocumentSummary {
  return {
    id: `doc-${index}`,
    filename: `invoice-${index}.pdf`,
    original_filename: `invoice-${index}.pdf`,
    extension: "pdf",
    mime_type: "application/pdf",
    size_bytes: 1200,
    page_count: 2,
    sheet_count: null,
    batch_id: null,
    uploaded_by: null,
    language: "en",
    status: "completed",
    stage: "done",
    progress: 100,
    doc_type: "invoice",
    needs_review: false,
    review_status: "approved",
    has_text_layer: true,
    ocr_used: false,
    ocr_pages: null,
    quality_score: null,
    is_near_duplicate: false,
    duplicate_of: null,
    error_code: null,
    error_message: null,
    processing_ms: 800,
    created_at: "2026-03-27T09:00:00Z",
    completed_at: "2026-03-27T09:01:00Z",
    invoice_number: `INV-${1000 + index}`,
    supplier_name: `Supplier ${index}`,
    invoice_date: "2026-03-20",
    currency: "USD",
    total: 1234.5 + index,
    ...overrides,
  };
}

function matchesParams(doc: DocumentSummary, params: DocumentListParams): boolean {
  if (params.status && doc.status !== params.status) return false;
  if (params.doc_type && doc.doc_type !== params.doc_type) return false;
  if (params.supplier && !(doc.supplier_name ?? "").toLowerCase().includes(params.supplier.toLowerCase())) {
    return false;
  }
  if (params.needs_review !== undefined && params.needs_review !== null && doc.needs_review !== params.needs_review) {
    return false;
  }
  return true;
}

interface ApiMock {
  api: LedgerApi;
  listDocuments: ReturnType<typeof vi.fn>;
  exportDocuments: ReturnType<typeof vi.fn>;
  reprocessDocument: ReturnType<typeof vi.fn>;
  deleteDocument: ReturnType<typeof vi.fn>;
}

function createMockApi(docs: DocumentSummary[], options?: { total?: number }): ApiMock {
  let current = [...docs];
  const listDocuments = vi.fn(async (params: DocumentListParams = {}): Promise<DocumentList> => {
    const matching = current.filter((doc) => matchesParams(doc, params));
    const limit = params.limit ?? 25;
    const offset = params.offset ?? 0;
    return {
      items: matching.slice(offset, offset + limit),
      total: options?.total ?? matching.length,
      limit,
      offset,
    };
  });
  const exportDocuments = vi.fn(async (body: ExportIn) => ({
    blob: new Blob([`export:${body.format}`], { type: "text/plain" }),
    filename: `ledgerlens-documents.${body.format}`,
  }));
  const reprocessDocument = vi.fn(async (id: string) => ({
    document_id: id,
    job_id: `job-${id}`,
    status: "queued",
  }));
  const deleteDocument = vi.fn(async (id: string) => {
    current = current.filter((doc) => doc.id !== id);
  });
  const api = {
    listDocuments,
    exportDocuments,
    reprocessDocument,
    deleteDocument,
  } as unknown as LedgerApi;
  return { api, listDocuments, exportDocuments, reprocessDocument, deleteDocument };
}

function renderDocuments(api: LedgerApi, initialEntry = "/documents") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <ApiProvider api={api}>
          <MemoryRouter initialEntries={[initialEntry]}>
            <Routes>
              <Route path="/documents" element={<DocumentsPage />} />
              <Route path="/documents/:documentId" element={<div data-testid="detail-stub">detail</div>} />
              <Route path="/upload" element={<div data-testid="upload-stub">upload</div>} />
            </Routes>
          </MemoryRouter>
        </ApiProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

const originalMatchMedia = window.matchMedia;

function setNarrow(narrow: boolean) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: narrow && query.includes("max-width"),
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
}

describe("DocumentsPage", () => {
  beforeEach(() => {
    setNarrow(false);
    Object.defineProperty(URL, "createObjectURL", {
      writable: true,
      configurable: true,
      value: vi.fn(() => "blob:mock"),
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      writable: true,
      configurable: true,
      value: vi.fn(),
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  });

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    vi.restoreAllMocks();
  });

  it("renders the table with identity, status, totals and sortable headers", async () => {
    const docs = [
      makeDoc(1, { supplier_name: "Acme Supplies", invoice_number: "INV-1042", needs_review: true, review_status: "pending" }),
      makeDoc(2, {
        supplier_name: null,
        invoice_number: null,
        filename: "scan-002.pdf",
        status: "failed",
        review_status: "pending",
        needs_review: true,
        is_near_duplicate: true,
        currency: "EUR",
        total: 99,
      }),
    ];
    const mock = createMockApi(docs);
    renderDocuments(mock.api);

    const rows = await screen.findAllByTestId("documents-row");
    expect(rows).toHaveLength(2);
    expect(screen.getByTestId("documents-table").tagName).toBe("TABLE");
    expect(screen.getByTestId("documents-page")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Documents" })).toBeInTheDocument();
    expect(screen.getByText("Acme Supplies")).toBeInTheDocument();
    expect(screen.getByText("INV-1042")).toBeInTheDocument();
    expect(screen.getByText("1,235.50 USD")).toBeInTheDocument();
    expect(screen.getByText("99.00 EUR")).toBeInTheDocument();
    // Missing supplier falls back to the filename as the primary identity (never an em dash).
    expect(within(rows[1]).getByText("scan-002.pdf")).toBeInTheDocument();
    expect(within(rows[1]).queryByText("—")).not.toBeInTheDocument();
    // Status vocabulary (never colour alone).
    expect(within(rows[0]).getByText("Needs review")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Failed")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Possible duplicate")).toBeInTheDocument();
    // Caption + scope headers.
    expect(screen.getByText("Documents", { selector: "caption" })).toBeInTheDocument();
    expect(screen.getAllByRole("columnheader").length).toBeGreaterThanOrEqual(8);
    expect(screen.getByTestId("documents-summary")).toHaveTextContent("Showing 1–2 of 2 documents");
    expect(mock.listDocuments).toHaveBeenCalledWith({
      sort: "created_at",
      order: "desc",
      limit: 25,
      offset: 0,
    });
  });

  it("sorts from headers and resets to the first page", async () => {
    const mock = createMockApi([makeDoc(1), makeDoc(2)]);
    renderDocuments(mock.api);
    await screen.findAllByTestId("documents-row");

    const totalHeader = screen
      .getAllByTestId("documents-sort")
      .find((button) => button.textContent?.includes("Total (incl. tax)"));
    expect(totalHeader).toBeDefined();
    fireEvent.click(totalHeader as HTMLElement);
    await waitFor(() =>
      expect(mock.listDocuments).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "total", order: "desc", offset: 0 }),
      ),
    );
    await waitFor(() => {
      const th = (totalHeader as HTMLElement).closest("th");
      expect(th).toHaveAttribute("aria-sort", "descending");
    });
    fireEvent.click(totalHeader as HTMLElement);
    await waitFor(() =>
      expect(mock.listDocuments).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "total", order: "asc", offset: 0 }),
      ),
    );
  });

  it("applies filters from the panel, shows chips + filtered state, and clears them", async () => {
    const user = userEvent.setup();
    const mock = createMockApi([
      makeDoc(1, { supplier_name: "Acme Supplies" }),
      makeDoc(2, { supplier_name: "Globex" }),
    ]);
    renderDocuments(mock.api);
    await screen.findAllByTestId("documents-row");

    fireEvent.click(screen.getByTestId("documents-filter-toggle"));
    await user.type(screen.getByTestId("filter-supplier"), "Acme");

    await waitFor(() =>
      expect(mock.listDocuments).toHaveBeenLastCalledWith(
        expect.objectContaining({ supplier: "Acme", offset: 0 }),
      ),
    );
    await waitFor(() => expect(screen.getAllByTestId("documents-row")).toHaveLength(1));
    expect(screen.getByTestId("documents-summary")).toHaveTextContent(
      "Showing 1–1 of 1 documents matching filters",
    );
    expect(screen.getByText("Filtered")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Active filters" })).toHaveTextContent("Supplier: Acme");

    fireEvent.click(screen.getByTestId("documents-chips-clear"));
    await waitFor(() => expect(screen.getAllByTestId("documents-row")).toHaveLength(2));
    expect(screen.queryByText("Filtered")).not.toBeInTheDocument();
  });

  it("honours deep links from the dashboard (needs_review / status / has_findings)", async () => {
    const mock = createMockApi([
      makeDoc(1, { status: "failed", needs_review: true, review_status: "pending" }),
      makeDoc(2, { status: "completed" }),
    ]);
    renderDocuments(mock.api, "/documents?status=failed&needs_review=true");

    await waitFor(() =>
      expect(mock.listDocuments).toHaveBeenCalledWith(
        expect.objectContaining({ status: "failed", needs_review: true, offset: 0 }),
      ),
    );
    expect(screen.getByTestId("filter-status")).toHaveValue("failed");
    expect(screen.getByTestId("filter-needs-review")).toHaveValue("true");
    expect(await screen.findAllByTestId("documents-row")).toHaveLength(1);
  });

  it("shows the unfiltered and filtered empty states with their actions", async () => {
    const empty = createMockApi([]);
    const { unmount } = renderDocuments(empty.api);
    expect(await screen.findByTestId("documents-empty")).toBeInTheDocument();
    expect(screen.getByText("No documents yet")).toBeInTheDocument();
    unmount();

    const mock = createMockApi([makeDoc(1, { supplier_name: "Acme" })]);
    renderDocuments(mock.api, "/documents?supplier=Nothing");
    expect(await screen.findByTestId("documents-filtered-empty")).toBeInTheDocument();
    expect(screen.getByText("No documents match these filters")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("documents-clear-filters"));
    expect(await screen.findAllByTestId("documents-row")).toHaveLength(1);
  });

  it("selects rows and bulk deletes with confirmation", async () => {
    const mock = createMockApi([makeDoc(1), makeDoc(2), makeDoc(3)]);
    renderDocuments(mock.api);
    const rows = await screen.findAllByTestId("documents-row");
    expect(screen.queryByTestId("documents-bulk-bar")).not.toBeInTheDocument();

    fireEvent.click(within(rows[0]).getByTestId("documents-select-row"));
    fireEvent.click(within(rows[1]).getByTestId("documents-select-row"));
    expect(screen.getByTestId("documents-bulk-bar")).toHaveTextContent("2 documents selected");

    fireEvent.click(screen.getByTestId("documents-bulk-delete"));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Delete 2 documents?")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete 2 documents" }));

    await waitFor(() => expect(mock.deleteDocument).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("2 documents deleted")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId("documents-bulk-bar")).not.toBeInTheDocument());
    expect(await screen.findAllByTestId("documents-row")).toHaveLength(1);
  });

  it("bulk reprocesses selected rows and reports progress", async () => {
    const mock = createMockApi([makeDoc(1), makeDoc(2)]);
    renderDocuments(mock.api);
    await screen.findAllByTestId("documents-row");

    fireEvent.click(screen.getByTestId("documents-select-all"));
    expect(screen.getByTestId("documents-bulk-bar")).toHaveTextContent("2 documents selected");
    fireEvent.click(screen.getByTestId("documents-bulk-reprocess"));

    await waitFor(() => expect(mock.reprocessDocument).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("Reprocessing 2 documents")).toBeInTheDocument();
    expect(mock.reprocessDocument).toHaveBeenCalledWith("doc-1");
    expect(mock.reprocessDocument).toHaveBeenCalledWith("doc-2");
  });

  it("opens the row actions menu for reprocess and confirmed single delete", async () => {
    const mock = createMockApi([makeDoc(1, { filename: "march-invoice.pdf" })]);
    renderDocuments(mock.api);
    const row = (await screen.findAllByTestId("documents-row"))[0];
    const kebab = within(row).getByTestId("documents-row-actions");
    expect(kebab).toHaveAttribute("aria-label", "Actions for march-invoice.pdf");

    fireEvent.click(kebab);
    fireEvent.click(await screen.findByRole("menuitem", { name: "Reprocess document" }));
    await waitFor(() => expect(mock.reprocessDocument).toHaveBeenCalledWith("doc-1"));
    expect(await screen.findByText("Reprocessing document")).toBeInTheDocument();

    fireEvent.click(kebab);
    fireEvent.click(await screen.findByRole("menuitem", { name: "Delete document" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Delete invoice?")).toBeInTheDocument();
    expect(within(dialog).getByText("march-invoice.pdf")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete document" }));
    await waitFor(() => expect(mock.deleteDocument).toHaveBeenCalledWith("doc-1"));
    expect(await screen.findByText("Document deleted")).toBeInTheDocument();
  });

  it("paginates with previous/next and page size, keeping the offset in the query", async () => {
    const docs = Array.from({ length: 25 }, (_, index) => makeDoc(index + 1));
    const mock = createMockApi(docs, { total: 60 });
    mock.listDocuments.mockImplementation(async (params: DocumentListParams = {}) => ({
      items: docs.slice(0, params.limit ?? 25),
      total: 60,
      limit: params.limit ?? 25,
      offset: params.offset ?? 0,
    }));
    renderDocuments(mock.api);
    await screen.findAllByTestId("documents-row");

    expect(screen.getByTestId("documents-prev")).toBeDisabled();
    expect(screen.getByTestId("documents-next")).not.toBeDisabled();
    expect(screen.getByTestId("documents-summary")).toHaveTextContent("Showing 1–25 of 60 documents");

    fireEvent.click(screen.getByTestId("documents-next"));
    await waitFor(() =>
      expect(mock.listDocuments).toHaveBeenLastCalledWith(
        expect.objectContaining({ offset: 25, limit: 25 }),
      ),
    );
    await waitFor(() => expect(screen.getByTestId("documents-prev")).not.toBeDisabled());

    fireEvent.change(screen.getByTestId("documents-page-size"), { target: { value: "50" } });
    await waitFor(() =>
      expect(mock.listDocuments).toHaveBeenLastCalledWith(
        expect.objectContaining({ offset: 0, limit: 50 }),
      ),
    );
  });

  it("exports the current filters as CSV", async () => {
    const mock = createMockApi([makeDoc(1, { supplier_name: "Acme" })]);
    renderDocuments(mock.api, "/documents?supplier=Acme");
    await screen.findAllByTestId("documents-row");

    fireEvent.click(screen.getByTestId("documents-export-csv"));
    await waitFor(() =>
      expect(mock.exportDocuments).toHaveBeenCalledWith({ format: "csv", supplier: "Acme" }),
    );
    expect(await screen.findByText("CSV export downloaded")).toBeInTheDocument();
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
  });

  it("windows long pages in a scroll container (>30 rows)", async () => {
    const docs = Array.from({ length: 40 }, (_, index) => makeDoc(index + 1));
    const mock = createMockApi(docs);
    // Page size 50 keeps all 40 rows on one page, above the virtualize threshold.
    renderDocuments(mock.api, "/documents?limit=50");
    await screen.findByTestId("documents-table-scroll");
    const initialRows = screen.getAllByTestId("documents-row");
    expect(initialRows.length).toBeLessThan(40);
    expect(initialRows.length).toBeGreaterThan(0);
    expect(initialRows[0]).toHaveAttribute("data-document-id", "doc-1");

    const scroller = screen.getByTestId("documents-table-scroll");
    scroller.scrollTop = 560;
    fireEvent.scroll(scroller);
    await waitFor(() => {
      const nextRows = screen.getAllByTestId("documents-row");
      expect(nextRows[0]).not.toHaveAttribute("data-document-id", "doc-1");
    });
  });

  it("collapses to stacked cards on narrow screens with status and actions visible", async () => {
    setNarrow(true);
    const mock = createMockApi([makeDoc(1, { supplier_name: "Acme Supplies" }), makeDoc(2)]);
    renderDocuments(mock.api);

    const rows = await screen.findAllByTestId("documents-row");
    expect(rows).toHaveLength(2);
    expect(screen.queryByTestId("documents-table-scroll")).not.toBeInTheDocument();
    expect(within(rows[0]).getByText("Acme Supplies")).toBeInTheDocument();
    expect(within(rows[0]).getByText("1,235.50 USD")).toBeInTheDocument();
    expect(within(rows[0]).getByText(/Invoice date/)).toBeInTheDocument();
    expect(within(rows[0]).getByTestId("documents-row-actions")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("link", { name: "Open invoice-1.pdf" })).toBeInTheDocument();
    expect(screen.getByTestId("documents-select-all")).toBeInTheDocument();
  });

  it("shows an error state with retry when loading fails", async () => {
    const mock = createMockApi([makeDoc(1)]);
    mock.listDocuments.mockRejectedValueOnce(new Error("The local service didn't respond."));
    renderDocuments(mock.api);
    expect(await screen.findByText("Couldn't load documents")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Try again/ }));
    expect(await screen.findAllByTestId("documents-row")).toHaveLength(1);
  });
});
