import { useEffect, useRef, useState } from "react";
import { AlertTriangle, ChevronLeft, ChevronRight, RefreshCw, ZoomIn, ZoomOut } from "lucide-react";
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  Skeleton,
  Spinner,
  cn,
} from "../../components/ui";
import type { LedgerApi } from "../../data/DataContext";
import { errorMessage } from "../../lib/api-error";
import { fieldLabel } from "../../lib/domain";
import { useAssetUrl } from "../../lib/useAssetUrl";
import { fmtMoney, fmtNumber, fmtPercent } from "../../lib/format";
import type { EvidenceEntry, LineItem, PageOut } from "../../types";
import { EvidenceOverlay } from "./EvidenceOverlay";
import { evidenceBbox, evidenceBoxesForPage, evidenceForField, evidencePage } from "./helpers";

const MIN_ZOOM = 0.75;
const MAX_ZOOM = 2;
const ZOOM_STEP = 0.25;

/** Render scale for the PDF canvas backing store before device pixel ratio. */
const PDF_BASE_SCALE = 1.5;

const IMAGE_EXTENSIONS = new Set(["jpg", "jpeg", "png", "tif", "tiff"]);
const SPREADSHEET_EXTENSIONS = new Set(["xlsx", "xls", "csv"]);

export type ViewerKind = "pdf" | "image" | "spreadsheet" | "other";

export function viewerKind(extension: string | null | undefined): ViewerKind {
  const ext = (extension ?? "").toLowerCase().replace(/^\./, "");
  if (ext === "pdf") return "pdf";
  if (IMAGE_EXTENSIONS.has(ext)) return "image";
  if (SPREADSHEET_EXTENSIONS.has(ext)) return "spreadsheet";
  return "other";
}

function pageSourceNote(page: PageOut): string | null {
  const source = (page.source ?? "").toLowerCase();
  if (source === "ocr") {
    return page.mean_conf !== null && page.mean_conf !== undefined
      ? `OCR · ${fmtPercent(page.mean_conf)} mean confidence`
      : "OCR";
  }
  if (source === "text_layer" || source === "text" || source === "pdf_text") return "Text layer";
  if (!source) return null;
  const label = source.replace(/[_-]+/g, " ").replace(/\b\w/g, (char) => char.toUpperCase());
  return page.mean_conf !== null && page.mean_conf !== undefined
    ? `${label} · ${fmtPercent(page.mean_conf)} mean confidence`
    : label;
}

// ---------------------------------------------------------------------------
// Local error block (ErrorState only offers one retry action)
// ---------------------------------------------------------------------------

interface ViewerErrorProps {
  message: string;
  onRetry: () => void;
  fallbackLabel?: string;
  onFallback?: () => void;
}

function ViewerError({ message, onRetry, fallbackLabel, onFallback }: ViewerErrorProps) {
  return (
    <div role="alert" className="flex max-w-md flex-col items-center gap-3 text-center">
      <span
        aria-hidden="true"
        className="flex h-10 w-10 items-center justify-center rounded-full border border-danger/25 bg-danger-soft text-danger"
      >
        <AlertTriangle className="h-5 w-5" />
      </span>
      <p className="text-sm leading-6 text-text">{message}</p>
      <div className="flex flex-wrap items-center justify-center gap-2">
        <Button size="sm" variant="secondary" leftIcon={<RefreshCw />} onClick={onRetry}>
          Try again
        </Button>
        {fallbackLabel && onFallback ? (
          <Button
            size="sm"
            variant="secondary"
            data-testid="source-viewer-fallback"
            onClick={onFallback}
          >
            {fallbackLabel}
          </Button>
        ) : null}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page image (works for image uploads and as the PDF.js fallback)
// ---------------------------------------------------------------------------

interface PageImageProps {
  api: Pick<LedgerApi, "resolveAsset">;
  rawUrl: string;
  alt: string;
  /** True when the wrapper already has an aspect-ratio box to fill. */
  fill: boolean;
}

function PageImage({ api, rawUrl, alt, fill }: PageImageProps) {
  const asset = useAssetUrl(api, rawUrl);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");

  useEffect(() => {
    setStatus("loading");
  }, [asset.url]);

  if (asset.error || status === "error") {
    return (
      <div className="flex min-h-64 items-center justify-center p-6">
        <ViewerError
          message="Couldn't load this page image. The local service may be unavailable."
          onRetry={() => {
            setStatus("loading");
            asset.retry();
          }}
        />
      </div>
    );
  }

  return (
    <>
      {asset.loading || status === "loading" ? (
        <div className="flex min-h-64 items-center justify-center p-6">
          <Spinner label="Loading page…" />
        </div>
      ) : null}
      {asset.url ? (
        <img
          key={asset.url}
          src={asset.url}
          alt={alt}
          draggable={false}
          onLoad={() => setStatus("ready")}
          onError={() => setStatus("error")}
          className={cn(
            status === "ready" ? "block" : "hidden",
            fill ? "h-full w-full object-contain" : "h-auto w-full",
          )}
        />
      ) : null}
    </>
  );
}

// ---------------------------------------------------------------------------
// PDF.js canvas (lazy — pdfjs-dist is only loaded inside this effect)
// ---------------------------------------------------------------------------

let pdfWorkerUrlPromise: Promise<string> | null = null;

/**
 * PDF.js v6 ships its worker only as `.mjs`. Production nginx does not know the
 * `mjs` extension and serves it as `application/octet-stream` with `nosniff`,
 * which makes `new Worker(url, { type: "module" })` fail. Fetch the same-origin
 * worker asset once and hand PDF.js a Blob URL (allowed by `worker-src 'self'
 * blob:` in the CSP) with a JavaScript MIME type so module loading succeeds.
 */
function getPdfWorkerUrl(): Promise<string> {
  if (!pdfWorkerUrlPromise) {
    pdfWorkerUrlPromise = (async () => {
      const workerModule = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
      const response = await fetch(workerModule.default);
      if (!response.ok) throw new Error(`PDF worker download failed (${response.status})`);
      const blob = new Blob([await response.text()], { type: "text/javascript" });
      return URL.createObjectURL(blob);
    })().catch((error: unknown) => {
      pdfWorkerUrlPromise = null;
      throw error;
    });
  }
  return pdfWorkerUrlPromise;
}

interface PdfCanvasProps {
  api: Pick<LedgerApi, "resolveAsset">;
  rawUrl: string;
  pageNo: number;
  zoom: number;
  filename: string;
  attempt: number;
  onRetry: () => void;
  onShowImage: () => void;
  onAspect: (ratio: number) => void;
}

interface DestroyableTask {
  destroy: () => Promise<void>;
}

interface CancellableRenderTask {
  cancel: () => void;
  promise: Promise<void>;
}

function isPdfCancellation(error: unknown): boolean {
  const name = error instanceof Error ? error.name : "";
  const message = error instanceof Error ? error.message : String(error ?? "");
  return (
    name === "RenderingCancelledException" ||
    name === "AbortException" ||
    /cancel/i.test(message)
  );
}

function PdfCanvas({
  api,
  rawUrl,
  pageNo,
  zoom,
  filename,
  attempt,
  onRetry,
  onShowImage,
  onAspect,
}: PdfCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const asset = useAssetUrl(api, rawUrl);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");

  useEffect(() => {
    if (asset.loading || asset.error || !asset.url) return;
    let cancelled = false;
    let loadingTask: DestroyableTask | null = null;
    let renderTask: CancellableRenderTask | null = null;

    async function run() {
      setStatus("loading");
      try {
        // Dynamic imports keep PDF.js and its worker out of the main bundle.
        const pdfjs = await import("pdfjs-dist");
        const workerUrl = await getPdfWorkerUrl();
        if (cancelled) return;
        pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

        // Fetch the blob URL ourselves and hand PDF.js bytes: avoids PDF.js
        // range-request support differences for blob: URLs.
        const bytesResponse = await fetch(asset.url);
        if (cancelled) return;
        if (!bytesResponse.ok) throw new Error(`File download failed (${bytesResponse.status})`);
        const bytes = new Uint8Array(await bytesResponse.arrayBuffer());
        if (cancelled) return;
        const task = pdfjs.getDocument({ data: bytes });
        loadingTask = task;
        const pdf = await task.promise;
        if (cancelled) return;

        const page = await pdf.getPage(pageNo);
        if (cancelled) return;

        const viewport = page.getViewport({ scale: PDF_BASE_SCALE * zoom });
        const ratio = viewport.width / viewport.height;
        if (Number.isFinite(ratio) && ratio > 0) onAspect(ratio);

        const canvas = canvasRef.current;
        if (!canvas) return;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.max(1, Math.floor(viewport.width * dpr));
        canvas.height = Math.max(1, Math.floor(viewport.height * dpr));
        const context = canvas.getContext("2d");
        if (!context) throw new Error("Canvas rendering is not available in this browser.");

        const render = page.render({
          canvas,
          canvasContext: context,
          viewport,
          transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
        });
        renderTask = render;
        await render.promise;
        if (cancelled) return;
        setStatus("ready");
      } catch (error) {
        if (cancelled || isPdfCancellation(error)) return;
        setStatus("error");
      }
    }

    void run();

    return () => {
      cancelled = true;
      try {
        renderTask?.cancel();
      } catch {
        // Render already finished.
      }
      if (loadingTask) {
        void loadingTask.destroy().catch(() => undefined);
      }
    };
  }, [asset.url, asset.loading, asset.error, pageNo, zoom, attempt, onAspect]);

  return (
    <>
      <canvas
        ref={canvasRef}
        role="img"
        aria-label={`Page ${pageNo} of ${filename}`}
        className={status === "ready" ? "block h-full w-full" : "hidden"}
      />
      {asset.error || status === "error" ? (
        <div className="flex min-h-64 items-center justify-center p-6">
          <ViewerError
            message="Couldn't display this PDF page. The file may be unavailable or damaged."
            onRetry={() => {
              setStatus("loading");
              asset.retry();
              onRetry();
            }}
            fallbackLabel="Show page image"
            onFallback={onShowImage}
          />
        </div>
      ) : asset.loading || status === "loading" ? (
        <div className="flex min-h-64 items-center justify-center p-6">
          <Spinner label="Loading page…" />
        </div>
      ) : null}
    </>
  );
}

// ---------------------------------------------------------------------------
// SourceViewer
// ---------------------------------------------------------------------------

export interface SourceViewerProps {
  api: LedgerApi;
  documentId: string;
  filename: string;
  extension: string;
  pages: PageOut[];
  page: number;
  onPageChange: (page: number) => void;
  activeField: string | null;
  evidence: Record<string, EvidenceEntry[]> | null | undefined;
  lineItems: LineItem[];
  currency: string | null;
  pagesLoading: boolean;
  pagesError: unknown;
  onRetryPages: () => void;
}

export function SourceViewer({
  api,
  documentId,
  filename,
  extension,
  pages,
  page,
  onPageChange,
  activeField,
  evidence,
  lineItems,
  currency,
  pagesLoading,
  pagesError,
  onRetryPages,
}: SourceViewerProps) {
  const kind = viewerKind(extension);
  const totalPages = Math.max(1, pages.length);
  const safePage = Math.min(Math.max(1, page), totalPages);
  const pageInfo = pages.find((item) => item.page_no === safePage) ?? pages[safePage - 1] ?? null;

  const [zoom, setZoom] = useState(1);
  const [pdfAttempt, setPdfAttempt] = useState(0);
  const [pdfAspect, setPdfAspect] = useState<number | null>(null);
  const [forceImage, setForceImage] = useState(false);

  useEffect(() => {
    setZoom(1);
    setForceImage(false);
    setPdfAttempt(0);
    setPdfAspect(null);
  }, [documentId]);

  useEffect(() => {
    setPdfAspect(null);
  }, [safePage]);

  const zoomOut = () =>
    setZoom((value) => Math.max(MIN_ZOOM, Math.round((value - ZOOM_STEP) * 100) / 100));
  const zoomIn = () =>
    setZoom((value) => Math.min(MAX_ZOOM, Math.round((value + ZOOM_STEP) * 100) / 100));

  const entries = evidenceForField(evidence, activeField);
  const boxes = activeField ? evidenceBoxesForPage(evidence, activeField, safePage) : [];
  const hasAnyBbox = entries.some((entry) => evidenceBbox(entry) !== null);
  const otherPage =
    entries
      .map((entry) => evidencePage(entry))
      .find((entryPage): entryPage is number => entryPage !== null && entryPage !== safePage) ??
    null;
  const activeLabel = activeField ? fieldLabel(activeField) : "Source";

  // --- Spreadsheets: no page image ---------------------------------------
  if (kind === "spreadsheet") {
    return (
      <Card data-testid="document-viewer" className="overflow-hidden">
        <div className="border-b border-border px-4 py-3 sm:px-5">
          <h2 className="text-[0.9375rem] font-semibold leading-6 tracking-[-0.01em] text-text">Source</h2>
        </div>
        <div className="px-4 py-4 sm:px-5">
          <p className="text-sm leading-6 text-muted">
            Spreadsheets have no page preview. Use the Extraction and Raw text tabs.
          </p>
          {lineItems.length > 0 ? (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-sm">
                <caption className="sr-only">
                  Line items for the selected record{currency ? ` (${currency})` : ""}
                </caption>
                <thead>
                  <tr className="border-b border-border text-left text-xs font-medium text-muted">
                    <th scope="col" className="py-2 pr-3 font-medium">
                      Description
                    </th>
                    <th scope="col" className="py-2 pr-3 text-right font-medium">
                      Qty
                    </th>
                    <th scope="col" className="py-2 pr-3 text-right font-medium">
                      Unit price
                    </th>
                    <th scope="col" className="py-2 text-right font-medium">
                      Line total
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {lineItems.map((item, index) => (
                    <tr key={item.line_no ?? index} className="border-b border-border last:border-b-0">
                      <td className="py-2 pr-3 text-text">{item.description?.trim() || "—"}</td>
                      <td className="py-2 pr-3 text-right tabular text-text">{fmtNumber(item.quantity)}</td>
                      <td className="py-2 pr-3 text-right tabular text-text">
                        {fmtMoney(item.unit_price, currency, { showCode: false })}
                      </td>
                      <td className="py-2 text-right tabular text-text">
                        {fmtMoney(item.amount, currency, { showCode: false })}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="mt-3 text-sm leading-6 text-muted">
              No line items were extracted for this record.
            </p>
          )}
        </div>
      </Card>
    );
  }

  // --- Page metadata loading / error / empty ------------------------------
  if (pagesLoading) {
    return (
      <Card data-testid="document-viewer" className="overflow-hidden">
        <div className="border-b border-border px-4 py-3 sm:px-5">
          <h2 className="text-[0.9375rem] font-semibold leading-6 tracking-[-0.01em] text-text">Source</h2>
        </div>
        <div role="status" aria-live="polite" className="space-y-3 p-4 sm:p-5">
          <Skeleton className="h-8 w-56" />
          <Skeleton className="h-[26rem] w-full rounded-xl" />
          <span className="sr-only">Loading page preview…</span>
        </div>
      </Card>
    );
  }

  if (pagesError) {
    return (
      <Card data-testid="document-viewer" className="overflow-hidden">
        <div className="border-b border-border px-4 py-3 sm:px-5">
          <h2 className="text-[0.9375rem] font-semibold leading-6 tracking-[-0.01em] text-text">Source</h2>
        </div>
        <ErrorState
          title="Couldn't load the page preview"
          message={errorMessage(pagesError)}
          onRetry={onRetryPages}
        />
      </Card>
    );
  }

  if (pages.length === 0 || kind === "other") {
    return (
      <Card data-testid="document-viewer" className="overflow-hidden">
        <div className="border-b border-border px-4 py-3 sm:px-5">
          <h2 className="text-[0.9375rem] font-semibold leading-6 tracking-[-0.01em] text-text">Source</h2>
        </div>
        <EmptyState
          title="No page preview"
          description={
            kind === "other"
              ? "Preview isn't available for this file type. Check the Extraction and Raw text tabs, or open the original file."
              : "This document has no rendered pages. Check the Raw text tab or open the original file."
          }
        />
      </Card>
    );
  }

  // --- PDF / image viewer --------------------------------------------------
  const imageUrl = api.pageImageUrl(documentId, safePage);
  const pageAspect =
    pageInfo && pageInfo.width > 0 && pageInfo.height > 0 ? pageInfo.width / pageInfo.height : null;
  const aspect = pdfAspect ?? pageAspect;
  const sourceNote = pageInfo ? pageSourceNote(pageInfo) : null;
  const showZoom = kind === "pdf" || kind === "image";
  const pageAlt = `Page ${safePage} of ${filename}`;

  return (
    <Card data-testid="document-viewer" className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border px-4 py-3 sm:px-5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <h2 className="text-[0.9375rem] font-semibold leading-6 tracking-[-0.01em] text-text">Source</h2>
          <div className="ml-1 flex items-center gap-1">
            <Button
              size="sm"
              variant="secondary"
              className="w-8 px-0"
              aria-label="Previous page"
              data-testid="viewer-prev-page"
              onClick={() => onPageChange(safePage - 1)}
              disabled={safePage <= 1}
            >
              <ChevronLeft aria-hidden="true" />
            </Button>
            <span
              data-testid="viewer-page-label"
              className="px-1.5 text-sm tabular text-muted"
            >
              Page {safePage} of {totalPages}
            </span>
            <Button
              size="sm"
              variant="secondary"
              className="w-8 px-0"
              aria-label="Next page"
              data-testid="viewer-next-page"
              onClick={() => onPageChange(safePage + 1)}
              disabled={safePage >= totalPages}
            >
              <ChevronRight aria-hidden="true" />
            </Button>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {sourceNote ? <span className="text-xs text-muted">{sourceNote}</span> : null}
          {showZoom ? (
            <div role="group" aria-label="Zoom" className="flex items-center gap-1">
              <Button
                size="sm"
                variant="secondary"
                className="w-8 px-0"
                aria-label="Zoom out"
                onClick={zoomOut}
                disabled={zoom <= MIN_ZOOM}
              >
                <ZoomOut aria-hidden="true" />
              </Button>
              <span className="w-12 text-center text-xs tabular text-muted" aria-live="polite">
                {Math.round(zoom * 100)}%
              </span>
              <Button
                size="sm"
                variant="secondary"
                className="w-8 px-0"
                aria-label="Zoom in"
                onClick={zoomIn}
                disabled={zoom >= MAX_ZOOM}
              >
                <ZoomIn aria-hidden="true" />
              </Button>
            </div>
          ) : null}
        </div>
      </div>

      <div className="max-h-[78vh] overflow-auto bg-raised/40 p-4">
        <div className="mx-auto" style={{ width: `${Math.round(zoom * 100)}%` }}>
          <div
            className="relative mx-auto w-full overflow-hidden rounded-md border border-border bg-white shadow-sm"
            style={aspect ? { aspectRatio: String(aspect) } : undefined}
          >
            {kind === "pdf" ? (
              forceImage ? (
                <PageImage api={api} rawUrl={imageUrl} alt={pageAlt} fill={Boolean(aspect)} />
              ) : (
                <PdfCanvas
                  api={api}
                  rawUrl={api.documentFileUrl(documentId)}
                  pageNo={safePage}
                  zoom={zoom}
                  filename={filename}
                  attempt={pdfAttempt}
                  onRetry={() => setPdfAttempt((value) => value + 1)}
                  onShowImage={() => setForceImage(true)}
                  onAspect={setPdfAspect}
                />
              )
            ) : (
              <PageImage api={api} rawUrl={imageUrl} alt={pageAlt} fill={Boolean(aspect)} />
            )}
            <EvidenceOverlay boxes={boxes.map(({ bbox }) => ({ bbox, label: activeLabel }))} />
          </div>
        </div>
      </div>

      {activeField ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-2.5 text-xs leading-5 text-muted sm:px-5">
          {boxes.length > 0 ? (
            <span>
              Source region for <span className="font-medium text-text">{activeLabel}</span> — page {safePage}
            </span>
          ) : !hasAnyBbox && entries.length > 0 ? (
            <span>
              No source region for <span className="font-medium text-text">{activeLabel}</span> — this
              value was entered manually.
            </span>
          ) : otherPage !== null ? (
            <span className="flex flex-wrap items-center gap-2">
              <span>
                Source region for <span className="font-medium text-text">{activeLabel}</span> is on page{" "}
                {otherPage}.
              </span>
              <button
                type="button"
                onClick={() => onPageChange(otherPage)}
                className="inline-flex min-h-6 items-center rounded-md font-medium text-accent underline underline-offset-2 hover:decoration-2"
              >
                Show page {otherPage}
              </button>
            </span>
          ) : (
            <span>
              No source region on the page for <span className="font-medium text-text">{activeLabel}</span>.
            </span>
          )}
        </div>
      ) : null}
    </Card>
  );
}

export default SourceViewer;
