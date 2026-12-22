import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { ToastProvider } from "../../components/ui";
import { ApiProvider, type LedgerApi } from "../../data/DataContext";
import type { DocumentSummary, SystemInfo, UploadResponse } from "../../types";
import UploadPage from "../UploadPage";

const SYSTEM_INFO = {
  upload_limits: { max_upload_mb: 100, max_files_per_request: 20 },
} as unknown as SystemInfo;

const UPLOADED: DocumentSummary = {
  id: "doc-9",
  filename: "invoice.pdf",
  original_filename: "invoice.pdf",
  extension: ".pdf",
  mime_type: "application/pdf",
  size_bytes: 5,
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
  processing_ms: 100,
  created_at: "2026-03-27T10:00:00Z",
  completed_at: "2026-03-27T10:00:01Z",
  invoice_number: "INV-1",
  supplier_name: "Acme",
  invoice_date: "2026-03-27",
  currency: "USD",
  total: 10,
};

function makeApi(overrides: Partial<LedgerApi> = {}): LedgerApi {
  return {
    getSystemInfo: vi.fn().mockResolvedValue(SYSTEM_INFO),
    uploadDocuments: vi
      .fn()
      .mockResolvedValue({ documents: [UPLOADED], duplicates: [] } satisfies UploadResponse),
    getDocumentStatus: vi.fn().mockResolvedValue({
      id: "doc-9",
      status: "completed",
      stage: "done",
      progress: 100,
      needs_review: false,
      review_status: "auto_approved",
      error_code: null,
      error_message: null,
      updated_at: "2026-03-27T10:00:01Z",
    }),
    documentFileUrl: vi.fn((id: string) => `/api/v1/documents/${id}/file`),
    reprocessDocument: vi
      .fn()
      .mockResolvedValue({ document_id: "doc-9", job_id: "job-1", status: "queued" }),
    ...overrides,
  } as unknown as LedgerApi;
}

function renderPage(api: LedgerApi) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <ApiProvider api={api}>
          <MemoryRouter initialEntries={["/upload"]}>
            <UploadPage />
          </MemoryRouter>
        </ApiProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { user };
}

function chooseFile(name = "invoice.pdf") {
  const file = new File(["hello"], name, { type: "application/pdf" });
  fireEvent.change(screen.getByTestId("file-input"), { target: { files: [file] } });
}

describe("UploadPage demo reset", () => {
  it("clears the selection, batch name and tracked queue on ledgerlens:demo-reset", async () => {
    const api = makeApi();
    const { user } = renderPage(api);

    chooseFile();
    expect(await screen.findByText("Ready to upload (1)")).toBeInTheDocument();
    await user.type(screen.getByTestId("batch-name-input"), "March batch");
    await user.click(screen.getByTestId("upload-submit"));
    expect(await screen.findByTestId("upload-item")).toHaveTextContent("invoice.pdf");
    expect(api.uploadDocuments).toHaveBeenCalledTimes(1);

    act(() => {
      window.dispatchEvent(new Event("ledgerlens:demo-reset"));
    });

    expect(screen.queryByText("Ready to upload (1)")).not.toBeInTheDocument();
    expect(screen.queryByTestId("upload-item")).not.toBeInTheDocument();
    expect(screen.getByTestId("batch-name-input")).toHaveValue("");
  });

  it("ignores an upload response that resolves after a demo reset", async () => {
    let resolveUpload!: (value: UploadResponse) => void;
    const uploadDocuments = vi.fn(
      () =>
        new Promise<UploadResponse>((resolve) => {
          resolveUpload = resolve;
        }),
    );
    const api = makeApi({ uploadDocuments });
    const { user } = renderPage(api);

    chooseFile();
    expect(await screen.findByText("Ready to upload (1)")).toBeInTheDocument();
    await user.click(screen.getByTestId("upload-submit"));
    await waitFor(() => expect(uploadDocuments).toHaveBeenCalledTimes(1));

    act(() => {
      window.dispatchEvent(new Event("ledgerlens:demo-reset"));
    });
    await act(async () => {
      resolveUpload({ documents: [UPLOADED], duplicates: [] });
    });

    expect(screen.queryByTestId("upload-item")).not.toBeInTheDocument();
    expect(screen.queryByText("1 document queued for processing")).not.toBeInTheDocument();
  });
});
