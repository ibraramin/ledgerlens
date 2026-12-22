import { useQuery } from "@tanstack/react-query";
import { EmptyState, ErrorState, Skeleton } from "../../components/ui";
import { useApi } from "../../data/DataContext";
import { errorMessage } from "../../lib/api-error";
import { pluralize } from "../../lib/format";

export interface RawTextPanelProps {
  documentId: string;
}

/** Per-page raw text (text layer / OCR output). Fetches when mounted (Raw text tab active). */
export function RawTextPanel({ documentId }: RawTextPanelProps) {
  const api = useApi();
  const query = useQuery({
    queryKey: ["document-text", documentId],
    queryFn: () => api.getDocumentText(documentId),
  });

  if (query.isPending) {
    return (
      <div data-testid="raw-text-loading" role="status" aria-live="polite" className="space-y-3">
        <Skeleton className="h-8 w-40 rounded-lg" />
        <Skeleton className="h-36 w-full rounded-xl" />
        <Skeleton className="h-36 w-full rounded-xl" />
        <span className="sr-only">Loading extracted text…</span>
      </div>
    );
  }

  if (query.isError) {
    return (
      <ErrorState
        title="Couldn't load the extracted text"
        message={errorMessage(query.error)}
        onRetry={() => void query.refetch()}
      />
    );
  }

  const pages = Array.isArray(query.data.pages) ? query.data.pages : [];
  const hasText = pages.some((page) => (page.text ?? "").trim().length > 0);

  return (
    <div data-testid="raw-text-panel" className="space-y-4">
      {pages.length === 0 || !hasText ? (
        <EmptyState
          title="No text extracted"
          description="No text layer or OCR text was found for this document. Open the original file to read it directly."
        />
      ) : (
        pages.map((page) => (
          <section key={page.page_no} className="overflow-hidden rounded-xl border border-border">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-raised/50 px-4 py-2">
              <h3 className="text-sm font-semibold leading-6 text-text">Page {page.page_no}</h3>
              <span className="text-xs tabular text-muted">
                {pluralize(page.char_count ?? 0, "character")}
              </span>
            </div>
            {page.text && page.text.trim() ? (
              <pre className="max-h-[28rem] overflow-auto whitespace-pre-wrap break-words px-4 py-3 font-mono text-xs leading-6 text-text">
                {page.text}
              </pre>
            ) : (
              <p className="px-4 py-3 text-sm leading-6 text-muted">No text on this page.</p>
            )}
          </section>
        ))
      )}
    </div>
  );
}

export default RawTextPanel;
