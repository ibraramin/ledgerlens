/**
 * TypeScript DTOs mirroring the LedgerLens backend Pydantic schemas
 * (apps/api/ledgerlens/schemas.py). Wire format is snake_case; numbers arrive
 * as JSON numbers (Decimal is serialized at the API edge).
 */

// ---------------------------------------------------------------------------
// Documents & extraction
// ---------------------------------------------------------------------------

export interface DocumentSummary {
  id: string;
  filename: string;
  original_filename: string;
  extension: string;
  mime_type: string;
  size_bytes: number;
  page_count: number | null;
  sheet_count: number | null;
  batch_id: string | null;
  uploaded_by: string | null;
  language: string | null;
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

export interface LineItem {
  line_no?: number;
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  tax_rate?: number | null;
  amount: number | null;
}

export type LineItemInput = Partial<LineItem>;

export interface InvoiceData {
  document_type: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  due_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  supplier_address: string | null;
  customer_address: string | null;
  supplier_tax_id: string | null;
  customer_tax_id: string | null;
  currency: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  line_items: LineItem[];
  /** Optional extra canonical keys occasionally emitted by tests/fixtures. */
  payment_terms?: string | null;
  purchase_order?: string | null;
}

export interface EvidenceEntry {
  page: number;
  bbox: number[];
  snippet: string;
  source?: string;
  via?: string;
  line?: number;
}

export interface Extraction {
  version: number;
  origin: string;
  provider: string;
  model: string | null;
  prompt_version: string | null;
  runtime_ms: number | null;
  raw_response_digest: string | null;
  data: InvoiceData;
  confidence: Record<string, number>;
  evidence: Record<string, EvidenceEntry[]>;
  line_item_confidence: Array<Record<string, number>> | null;
  warnings: string[] | null;
  created_at: string;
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
  record_index: number;
  blocks_auto_approval: boolean;
  resolution_note: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  extraction_version: number | null;
  detail: Record<string, unknown> | null;
  created_at: string | null;
  updated_at: string | null;
}

export type FindingOut = Finding;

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

export interface DocumentList {
  items: DocumentSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface StatusOut {
  id: string;
  status: string;
  stage: string;
  progress: number;
  needs_review: boolean;
  review_status: string;
  error_code: string | null;
  error_message: string | null;
  updated_at: string;
}

export interface UploadResponse {
  documents: DocumentSummary[];
  duplicates: DocumentSummary[];
}

export interface ExtractionPatch {
  record_index?: number;
  fields?: Partial<InvoiceData> | Record<string, unknown> | null;
  line_items?: LineItemInput[] | null;
  reason?: string | null;
}

export interface FindingResolveIn {
  action: "resolve" | "ignore";
  note?: string | null;
}

export interface VersionOut {
  version: number;
  origin: string;
  provider: string;
  model: string | null;
  prompt_version: string | null;
  runtime_ms: number | null;
  raw_response_digest: string | null;
  is_current: boolean;
  created_at: string;
  created_by: string | null;
  data: Record<string, unknown> | null;
  confidence: Record<string, unknown> | null;
}

export interface EventOut {
  id: number;
  at: string;
  actor: string;
  event_type: string;
  detail: Record<string, unknown>;
}

export interface DocumentHistory {
  document_id: string;
  versions: VersionOut[];
  events: EventOut[];
  findings: Finding[];
}

export interface RevalidateOut {
  document_id: string;
  records: number;
  findings: number;
  diff: Record<string, number>;
  needs_review: boolean;
  review_status: string;
  near_duplicate: boolean;
}

export interface ApproveOut {
  document_id: string;
  review_status: string;
  needs_review: boolean;
}

export interface ReprocessOut {
  document_id: string;
  job_id: string;
  status: string;
}

// ---------------------------------------------------------------------------
// Pages & text
// ---------------------------------------------------------------------------

export interface PageOut {
  page_no: number;
  width: number;
  height: number;
  source: string;
  char_count: number;
  mean_conf: number | null;
  quality: Record<string, unknown>;
  blocks_count: number;
  has_image: boolean;
}

export interface DocumentPagesOut {
  document_id: string;
  pages: PageOut[];
}

export interface PageTextOut {
  page_no: number;
  source: string;
  text: string;
  char_count: number;
}

export interface DocumentTextOut {
  document_id: string;
  page_count: number;
  char_count: number;
  text: string;
  pages: PageTextOut[];
}

// ---------------------------------------------------------------------------
// Search
// ---------------------------------------------------------------------------

export type SearchMode = "keyword" | "semantic" | "hybrid";

export interface SearchScoreBreakdown {
  bm25: number | null;
  vector: number | null;
  rrf: number | null;
  rerank: number | null;
}

export interface SearchItem {
  document_id: string;
  document: DocumentSummary;
  chunk_id: number;
  chunk_index: number;
  page_no: number;
  snippet: string;
  score: number;
  score_breakdown: SearchScoreBreakdown;
}

export interface SearchResponse {
  q: string;
  mode: string;
  items: SearchItem[];
  total: number;
  limit: number;
  next_cursor: string | null;
  took_ms: number;
  reranked: boolean;
  degraded: boolean;
  lexical_backend: string | null;
}

// ---------------------------------------------------------------------------
// Reconciliation
// ---------------------------------------------------------------------------

export interface ReconciliationIn {
  source_document_id: string;
  target_document_id: string;
  source_record_index?: number;
  target_record_index?: number;
  batch_id?: string | null;
}

export interface AutoReconcileIn {
  batch_id?: string | null;
}

export interface ReconciliationFieldResult {
  field: string;
  source_value: string | null;
  target_value: string | null;
  status: string;
  method: string;
}

export interface ReconciliationLineItemDifference {
  field: string;
  source_value: string | null;
  target_value: string | null;
}

export interface ReconciliationLineItemPair {
  source_line_no: number;
  target_line_no: number;
  status: string;
  description_similarity: number;
  differences: ReconciliationLineItemDifference[];
}

export interface ReconciliationLineItemResults {
  status?: string;
  source_count?: number;
  target_count?: number;
  matched_count: number;
  mismatched_count: number;
  pairs: ReconciliationLineItemPair[];
  unmatched_source: Array<Record<string, unknown>>;
  unmatched_target: Array<Record<string, unknown>>;
}

export interface ReconciliationOut {
  id: string;
  batch_id: string | null;
  source_document_id: string;
  target_document_id: string;
  source_record_index: number;
  target_record_index: number;
  status: string;
  score: number;
  field_results: ReconciliationFieldResult[];
  line_item_results: ReconciliationLineItemResults;
  created_at: string;
  created_by: string | null;
}

export interface ReconciliationList {
  items: ReconciliationOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface AutoReconcileOut {
  created: number;
  reconciliation_ids: string[];
  reconciliations: ReconciliationOut[];
}

/** UI-level suggested next action for a reconciliation or finding. */
export interface Recommendation {
  action: string;
  message: string;
  document_id?: string;
  severity?: string;
}

// ---------------------------------------------------------------------------
// Export, stats, jobs, system
// ---------------------------------------------------------------------------

export type ExportFormat = "csv" | "xlsx" | "json";

export interface ExportIn {
  format: ExportFormat;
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

export interface TimeseriesPoint {
  date: string;
  documents: number;
  completed: number;
  failed: number;
  pages: number;
  findings_created: number;
}

export interface TopSupplierOut {
  supplier: string;
  documents: number;
  total: number;
}

export interface StatsOverview {
  total_documents: number;
  by_status: Record<string, number>;
  by_type: Record<string, number>;
  by_review_status: Record<string, number>;
  needs_review: number;
  total_pages: number;
  ocr_pages: number;
  queue_depth: number;
  jobs: Record<string, number>;
  processing_p50_ms: number | null;
  processing_p95_ms: number | null;
  processing_count: number;
  findings_open: number;
  findings_by_rule: Record<string, number>;
  findings_by_severity: Record<string, number>;
  top_suppliers: TopSupplierOut[];
  daily_volume: TimeseriesPoint[];
  generated_at: string;
}

export interface StatsTimeseries {
  days: number;
  points: TimeseriesPoint[];
  generated_at: string;
}

export interface JobOut {
  id: string;
  document_id: string;
  type: string;
  status: string;
  attempt: number;
  max_attempts: number;
  queue: string;
  worker: string | null;
  error_code: string | null;
  error_message: string | null;
  queued_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface JobList {
  items: JobOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface JobReprocessOut {
  source_job_id: string | null;
  job_id: string;
  document_id: string;
  status: string;
}

export interface ReprocessFailedOut {
  requeued: number;
  jobs: JobReprocessOut[];
}

export interface EmbeddingsInfo {
  provider: string;
  model: string;
  dim: number;
}

export interface RerankerInfo {
  provider: string;
  model: string;
}

export interface SearchLimits {
  default_limit: number;
  max_limit: number;
  candidate_limit: number;
  rrf_k: number;
  rerank_top_k: number;
}

export interface ValidationThresholds {
  abs_tol: number;
  rel_tol: number;
  low_confidence: number;
  low_ocr_quality: number;
  low_ocr_mean_conf: number;
}

export interface UploadLimits {
  max_upload_mb: number;
  max_files_per_request: number;
  max_pdf_pages: number;
}

export interface RenderLimits {
  max_image_pixels: number;
  ocr_render_dpi: number;
  ocr_max_render_pixels: number;
  page_image_default_dpi: number;
  page_image_max_dpi: number;
}

export interface AuthInfo {
  enabled: boolean;
  note: string;
}

export interface LlmInfo {
  provider: string;
  model: string;
  api_style: string;
  endpoint_host: string;
}

export interface SystemInfo {
  version: string;
  environment: string;
  extraction_mode: string;
  llm_model: string;
  llm?: LlmInfo;
  embeddings: EmbeddingsInfo;
  reranker: RerankerInfo;
  search_limits: SearchLimits;
  validation_thresholds: ValidationThresholds;
  upload_limits: UploadLimits;
  render_limits: RenderLimits;
  auth: AuthInfo;
}

export interface HealthOut {
  status: string;
  service: string;
  version: string;
}

export interface ReadyOut {
  status: string;
  checks: Record<string, boolean>;
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

export interface ApiErrorBody {
  code: string;
  message: string;
  details: unknown;
  request_id: string;
}

export interface ErrorEnvelope {
  error: ApiErrorBody;
}

// ---------------------------------------------------------------------------
// Query params
// ---------------------------------------------------------------------------

export type DocumentSort =
  | "created_at"
  | "updated_at"
  | "total"
  | "supplier_name"
  | "invoice_date"
  | "status"
  | "filename";

export interface DocumentListParams {
  status?: string | null;
  needs_review?: boolean | null;
  doc_type?: string | null;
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
  sort?: DocumentSort | null;
  order?: "asc" | "desc" | null;
  limit?: number | null;
  offset?: number | null;
}

export interface SearchParams {
  q: string;
  mode?: SearchMode | null;
  rerank?: boolean | null;
  status?: string | null;
  needs_review?: boolean | null;
  doc_type?: string | null;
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
  limit?: number | null;
  cursor?: string | null;
}

export interface JobListParams {
  status?: string | null;
  type?: string | null;
  document_id?: string | null;
  queue?: string | null;
  limit?: number | null;
  offset?: number | null;
}

export interface ReconciliationListParams {
  document_id?: string | null;
  status?: string | null;
  batch_id?: string | null;
  limit?: number | null;
  offset?: number | null;
}

export interface TokenOut {
  id: string;
  name: string;
  prefix: string;
  scopes: string[];
  created_at: string;
  last_used_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
}

export interface TokenCreatedOut extends TokenOut {
  /** Returned once at creation; only the SHA-256 hash is stored server-side. */
  token: string;
}

export interface TokenListOut {
  tokens: TokenOut[];
}

export interface TokenCreateIn {
  name: string;
  scopes?: string[];
  expires_at?: string | null;
}

// ---------------------------------------------------------------------------
// Admin LLM provider settings (BYOK)
// ---------------------------------------------------------------------------

export interface LlmProviderSettings {
  source: "ui" | "env";
  base_url: string;
  model: string;
  api_style: string;
  endpoint_host: string;
  api_key_set: boolean;
  api_key_hint: string | null;
  extra_headers_keys: string[];
  session_id_set: boolean;
  encryption_configured: boolean;
}

export interface LlmProviderSettingsInput {
  base_url: string;
  model: string;
  api_style: string;
  api_key?: string | null;
  clear_api_key?: boolean;
  extra_headers?: Record<string, unknown> | null;
  session_id?: string | null;
}

export interface LlmProviderTestInput {
  base_url?: string | null;
  model?: string | null;
  api_style?: string | null;
  api_key?: string | null;
  extra_headers?: Record<string, unknown> | null;
  session_id?: string | null;
}

export interface LlmProviderTestResult {
  ok: boolean;
  error: string | null;
  latency_ms: number;
}
