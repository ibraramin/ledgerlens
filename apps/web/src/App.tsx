import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { getDocument, listDocuments, uploadDocuments } from "./api";
import type { DocumentDetail, DocumentSummary } from "./types";

function fmtMoney(value: number | null | undefined, currency?: string | null): string {
  if (value === null || value === undefined) return "—";
  const code = currency || "USD";
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: code }).format(value);
  } catch {
    return `${value.toFixed(2)} ${code}`;
  }
}

function StatusBadge({ status, needsReview }: { status: string; needsReview: boolean }) {
  const label = status === "completed" ? (needsReview ? "needs review" : "completed") : status;
  return (
    <span className={`badge badge-${status}${needsReview ? " badge-review" : ""}`}>{label}</span>
  );
}

function DetailPanel({ doc }: { doc: DocumentDetail }) {
  const data = doc.extraction?.data;
  if (doc.status === "failed") {
    return (
      <div className="panel-empty">
        <h3>Processing failed</h3>
        <p className="error-text">
          <strong>{doc.error_code}</strong> — {doc.error_message}
        </p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="panel-empty">
        <h3>Waiting for processing…</h3>
        <p>
          {doc.stage} · {doc.progress}%
        </p>
      </div>
    );
  }

  const rows: Array<[string, string]> = [
    ["Invoice number", data.invoice_number ?? "—"],
    ["Invoice date", data.invoice_date ?? "—"],
    ["Supplier", data.supplier_name ?? "—"],
    ["Customer", data.customer_name ?? "—"],
    ["Currency", data.currency ?? "—"],
    ["Subtotal", fmtMoney(data.subtotal, data.currency)],
    ["Tax", fmtMoney(data.tax, data.currency)],
    ["Total", fmtMoney(data.total, data.currency)],
  ];
  const items = data.line_items ?? [];

  return (
    <div>
      <div className="doc-meta">
        <span className="mono">{doc.filename}</span>
        <span>{(doc.size_bytes / 1024).toFixed(1)} KB</span>
        <span>
          {doc.sheet_count !== null && doc.sheet_count !== undefined
            ? `${doc.sheet_count} sheet(s)`
            : `${doc.page_count ?? "?"} page(s)`}
        </span>
        {doc.ocr_used ? (
          <span>OCR ({doc.ocr_pages ?? 0} page)</span>
        ) : doc.has_text_layer ? (
          <span>text layer</span>
        ) : null}
        {doc.records.length > 1 && <span>{doc.records.length} records</span>}
        <span>{doc.processing_ms ?? "—"} ms</span>
        <span>provider: {doc.extraction?.provider}</span>
      </div>

      {doc.records.length > 1 && (
        <p className="muted">
          Multiple invoice records in this file — showing record 1 of {doc.records.length}.
        </p>
      )}

      {doc.findings.length > 0 && (
        <div className="findings">
          <h3>Validation findings ({doc.findings.length})</h3>
          <ul>
            {doc.findings.map((finding) => (
              <li key={finding.id} className={`finding finding-${finding.severity}`}>
                <strong>{finding.rule_code}</strong>
                {finding.field ? ` · ${finding.field}` : ""} — {finding.message}
              </li>
            ))}
          </ul>
        </div>
      )}

      <dl className="fields-grid">
        {rows.map(([label, value]) => (
          <div key={label} className="field">
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>

      <h3 className="section-title">Line items ({items.length})</h3>
      {items.length === 0 ? (
        <p className="muted">No line items extracted.</p>
      ) : (
        <table className="items-table">
          <thead>
            <tr>
              <th>#</th>
              <th>Description</th>
              <th className="num">Qty</th>
              <th className="num">Unit price</th>
              <th className="num">Amount</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.line_no}>
                <td>{item.line_no}</td>
                <td>{item.description ?? "—"}</td>
                <td className="num">{item.quantity ?? "—"}</td>
                <td className="num">{fmtMoney(item.unit_price, data.currency)}</td>
                <td className="num">{fmtMoney(item.amount, data.currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export default function App() {
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const selectedRef = useRef<string | null>(null);

  useEffect(() => {
    selectedRef.current = selectedId;
  }, [selectedId]);

  const refresh = useCallback(async () => {
    try {
      const res = await listDocuments();
      setDocs(res.items);
      let id = selectedRef.current;
      if (!id && res.items.length > 0) {
        id = res.items[0].id;
        setSelectedId(id);
      }
      if (id) {
        const fresh = await getDocument(id);
        setDetail(fresh);
      } else {
        setDetail(null);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to refresh documents");
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      void refresh();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const selectDoc = useCallback(async (id: string) => {
    setSelectedId(id);
    try {
      setDetail(await getDocument(id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load document");
    }
  }, []);

  const onFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = event.target.files ? Array.from(event.target.files) : [];
    if (files.length === 0) return;
    setUploading(true);
    setError(null);
    try {
      const res = await uploadDocuments(files);
      const first = res.documents[0] ?? res.duplicates[0];
      if (first) setSelectedId(first.id);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  return (
    <div className="app">
      <header className="topbar">
        <div>
          <h1>LedgerLens</h1>
          <p className="subtitle">AI-powered document intelligence · PDF, scan, spreadsheet & CSV</p>
        </div>
        <div className="upload-box">
          <label className={`upload-btn${uploading ? " disabled" : ""}`}>
            {uploading ? "Uploading…" : "Upload documents"}
            <input
              ref={fileRef}
              type="file"
              accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv"
              multiple
              onChange={(event) => void onFileChange(event)}
              disabled={uploading}
              data-testid="file-input"
            />
          </label>
        </div>
      </header>

      {error && (
        <div className="error-banner" role="alert">
          {error}
        </div>
      )}

      <main className="layout">
        <section className="card list-card">
          <h2>Documents ({docs.length})</h2>
          {docs.length === 0 ? (
            <p className="muted">
              No documents yet. Upload a PDF, scan, spreadsheet or CSV file to get started.
            </p>
          ) : (
            <table className="docs-table">
              <thead>
                <tr>
                  <th>File</th>
                  <th>Status</th>
                  <th>Invoice #</th>
                  <th className="num">Total</th>
                </tr>
              </thead>
              <tbody>
                {docs.map((doc) => (
                  <tr
                    key={doc.id}
                    className={doc.id === selectedId ? "selected" : ""}
                    onClick={() => void selectDoc(doc.id)}
                    data-testid={`doc-row-${doc.id}`}
                  >
                    <td>
                      <div className="doc-name">{doc.filename}</div>
                      <div className="doc-sub">{doc.supplier_name ?? doc.stage}</div>
                    </td>
                    <td>
                      <StatusBadge status={doc.status} needsReview={doc.needs_review} />
                    </td>
                    <td className="mono">{doc.invoice_number ?? "—"}</td>
                    <td className="num">{fmtMoney(doc.total, doc.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="card detail-card">
          {detail ? (
            <>
              <div className="detail-header">
                <h2>Extraction</h2>
                <StatusBadge status={detail.status} needsReview={detail.needs_review} />
              </div>
              <DetailPanel doc={detail} />
            </>
          ) : (
            <div className="panel-empty">
              <h2>Select a document</h2>
              <p className="muted">Extraction results will appear here.</p>
            </div>
          )}
        </section>
      </main>

      <footer className="footer">
        LedgerLens · local-first document intelligence · <span className="mono">v0.1</span>
      </footer>
    </div>
  );
}
