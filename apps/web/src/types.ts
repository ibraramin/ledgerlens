export interface LineItem {
  line_no: number;
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
}

export interface InvoiceData {
  document_type?: string;
  invoice_number?: string | null;
  invoice_date?: string | null;
  due_date?: string | null;
  supplier_name?: string | null;
  customer_name?: string | null;
  currency?: string | null;
  subtotal?: number | null;
  tax?: number | null;
  total?: number | null;
  line_items?: LineItem[];
}

export interface DocumentSummary {
  id: string;
  filename: string;
  original_filename: string;
  extension: string;
  mime_type: string;
  size_bytes: number;
  page_count: number | null;
  sheet_count: number | null;
  status: string;
  stage: string;
  progress: number;
  doc_type: string | null;
  needs_review: boolean;
  review_status: string;
  has_text_layer: boolean | null;
  ocr_used: boolean;
  ocr_pages: number | null;
  quality_score: number | null;
  is_near_duplicate: boolean;
  duplicate_of: string | null;
  error_code: string | null;
  error_message: string | null;
  processing_ms: number | null;
  created_at: string;
  completed_at: string | null;
  invoice_number: string | null;
  supplier_name: string | null;
  invoice_date: string | null;
  currency: string | null;
  total: number | null;
}

export interface Finding {
  id: number;
  rule_code: string;
  severity: string;
  field: string | null;
  message: string;
  expected: string | null;
  actual: string | null;
  status: string;
}

export interface Extraction {
  version: number;
  origin: string;
  provider: string;
  model: string | null;
  prompt_version: string | null;
  runtime_ms: number | null;
  data: InvoiceData;
  confidence: Record<string, number>;
  evidence: Record<string, unknown>;
  line_item_confidence: Array<Record<string, number>> | null;
  warnings: string[] | null;
  created_at: string;
}

export interface RecordOut {
  record_index: number;
  extraction: Extraction | null;
  findings: Finding[];
}

export interface DocumentDetail extends DocumentSummary {
  extraction: Extraction | null;
  findings: Finding[];
  records: RecordOut[];
}

export interface UploadResponse {
  documents: DocumentSummary[];
  duplicates: DocumentSummary[];
}
