"""Pydantic API schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    original_filename: str
    extension: str
    mime_type: str
    size_bytes: int
    page_count: int | None = None
    sheet_count: int | None = None
    batch_id: uuid.UUID | None = None
    uploaded_by: str | None = None
    language: str | None = None
    status: str
    stage: str
    progress: int
    doc_type: str | None = None
    needs_review: bool = False
    review_status: str
    has_text_layer: bool | None = None
    ocr_used: bool = False
    ocr_pages: int | None = None
    quality_score: float | None = None
    is_near_duplicate: bool = False
    duplicate_of: uuid.UUID | None = None
    error_code: str | None = None
    error_message: str | None = None
    processing_ms: int | None = None
    created_at: datetime
    completed_at: datetime | None = None

    # Joined summary from invoice_records (record_index = 0); absent on ORM objects.
    invoice_number: str | None = None
    supplier_name: str | None = None
    invoice_date: str | None = None
    currency: str | None = None
    total: Decimal | None = None

    @field_serializer("total")
    def _serialize_total(self, value: Decimal | None) -> float | None:
        """Keep Decimal precision server-side; emit a 2-dp JSON number at the edge."""
        if value is None:
            return None
        return float(value.quantize(Decimal("0.01")))


class ExtractionOut(BaseModel):
    version: int
    origin: str
    provider: str
    model: str | None = None
    prompt_version: str | None = None
    runtime_ms: int | None = None
    raw_response_digest: str | None = None
    data: dict[str, Any]
    confidence: dict[str, Any]
    evidence: dict[str, Any]
    line_item_confidence: list[dict[str, Any]] | None = None
    warnings: list[str] | None = None
    created_at: datetime


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_code: str
    severity: str
    field: str | None = None
    message: str
    expected: str | None = None
    actual: str | None = None
    status: str
    record_index: int = 0
    blocks_auto_approval: bool = False
    resolution_note: str | None = None
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    extraction_version: int | None = None
    detail: dict[str, Any] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RecordOut(BaseModel):
    record_index: int
    extraction: ExtractionOut | None = None
    findings: list[FindingOut] = Field(default_factory=list)


class DocumentDetail(DocumentSummary):
    extraction: ExtractionOut | None = None
    findings: list[FindingOut] = Field(default_factory=list)
    records: list[RecordOut] = Field(default_factory=list)


class DocumentList(BaseModel):
    items: list[DocumentSummary]
    total: int
    limit: int
    offset: int


class StatusOut(BaseModel):
    id: uuid.UUID
    status: str
    stage: str
    progress: int
    needs_review: bool
    review_status: str
    error_code: str | None = None
    error_message: str | None = None
    updated_at: datetime


class UploadResponse(BaseModel):
    documents: list[DocumentSummary]
    duplicates: list[DocumentSummary]


class ExtractionPatch(BaseModel):
    """Manual correction payload: partial canonical fields and/or full line_items list."""

    record_index: int = Field(default=0, ge=0)
    fields: dict[str, Any] | None = None
    line_items: list[dict[str, Any]] | None = None
    reason: str | None = Field(default=None, max_length=500)


class FindingResolveIn(BaseModel):
    action: str = Field(pattern="^(resolve|ignore)$")
    note: str | None = Field(default=None, max_length=500)


class VersionOut(BaseModel):
    version: int
    origin: str
    provider: str
    model: str | None = None
    prompt_version: str | None = None
    runtime_ms: int | None = None
    raw_response_digest: str | None = None
    is_current: bool
    created_at: datetime
    created_by: str | None = None
    data: dict[str, Any] | None = None
    confidence: dict[str, Any] | None = None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    at: datetime
    actor: str
    event_type: str
    detail: dict[str, Any]


class DocumentHistory(BaseModel):
    document_id: uuid.UUID
    versions: list[VersionOut] = Field(default_factory=list)
    events: list[EventOut] = Field(default_factory=list)
    findings: list[FindingOut] = Field(default_factory=list)


class RevalidateOut(BaseModel):
    document_id: uuid.UUID
    records: int
    findings: int
    diff: dict[str, int]
    needs_review: bool
    review_status: str
    near_duplicate: bool


class ApproveOut(BaseModel):
    document_id: uuid.UUID
    review_status: str
    needs_review: bool


class ReprocessOut(BaseModel):
    document_id: uuid.UUID
    job_id: uuid.UUID
    status: str


# ---------------------------------------------------------------------------
# Plan 4: pages/text, search, reconciliation, export, stats, jobs
# ---------------------------------------------------------------------------


class PageOut(BaseModel):
    page_no: int
    width: float
    height: float
    source: str
    char_count: int
    mean_conf: float | None = None
    quality: dict[str, Any] = Field(default_factory=dict)
    blocks_count: int = 0
    has_image: bool = False


class DocumentPagesOut(BaseModel):
    document_id: uuid.UUID
    pages: list[PageOut] = Field(default_factory=list)


class PageTextOut(BaseModel):
    page_no: int
    source: str
    text: str
    char_count: int


class DocumentTextOut(BaseModel):
    document_id: uuid.UUID
    page_count: int
    char_count: int
    text: str
    pages: list[PageTextOut] = Field(default_factory=list)


class SearchScoreBreakdown(BaseModel):
    bm25: float | None = None
    vector: float | None = None
    rrf: float | None = None
    rerank: float | None = None


class SearchItem(BaseModel):
    document_id: uuid.UUID
    document: DocumentSummary
    chunk_id: int
    chunk_index: int
    page_no: int
    snippet: str
    score: float
    score_breakdown: SearchScoreBreakdown


class SearchResponse(BaseModel):
    q: str
    mode: str
    items: list[SearchItem] = Field(default_factory=list)
    total: int
    limit: int
    next_cursor: str | None = None
    took_ms: float
    reranked: bool = False
    degraded: bool = False
    lexical_backend: str | None = None


class ReconciliationIn(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "source_document_id": "4f1d5b0e-6b1a-4e1c-9a86-2f0f7f3d9f10",
                    "target_document_id": "b2a6e1d4-1c7a-4f09-8d24-6a9c4e7b3a21",
                    "source_record_index": 0,
                    "target_record_index": 0,
                }
            ]
        }
    )

    source_document_id: uuid.UUID
    target_document_id: uuid.UUID
    source_record_index: int = Field(default=0, ge=0)
    target_record_index: int = Field(default=0, ge=0)
    batch_id: uuid.UUID | None = None


class AutoReconcileIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"batch_id": None}]})

    batch_id: uuid.UUID | None = None


class ReconciliationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    batch_id: uuid.UUID | None = None
    source_document_id: uuid.UUID
    target_document_id: uuid.UUID
    source_record_index: int = 0
    target_record_index: int = 0
    status: str
    score: float
    field_results: list[dict[str, Any]] = Field(default_factory=list)
    line_item_results: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    created_by: str | None = None


class ReconciliationList(BaseModel):
    items: list[ReconciliationOut] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class AutoReconcileOut(BaseModel):
    created: int
    reconciliation_ids: list[uuid.UUID] = Field(default_factory=list)
    reconciliations: list[ReconciliationOut] = Field(default_factory=list)


class ExportIn(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"format": "csv", "doc_type": "invoice", "supplier": "acme"},
                {"format": "xlsx", "status": "completed", "has_findings": True},
            ]
        }
    )

    format: Literal["csv", "xlsx", "json"] = "csv"
    doc_type: str | None = None
    status: Literal["queued", "processing", "completed", "failed"] | None = None
    needs_review: bool | None = None
    supplier: str | None = None
    currency: str | None = None
    invoice_date_from: date | None = None
    invoice_date_to: date | None = None
    total_min: Decimal | None = None
    total_max: Decimal | None = None
    created_from: date | None = None
    created_to: date | None = None
    batch_id: uuid.UUID | None = None
    validation_rule: str | None = None
    has_findings: bool | None = None


class TopSupplierOut(BaseModel):
    supplier: str
    documents: int
    total: float


class TimeseriesPoint(BaseModel):
    date: str
    documents: int
    completed: int
    failed: int
    pages: int
    findings_created: int


class StatsOverview(BaseModel):
    total_documents: int
    by_status: dict[str, int]
    by_type: dict[str, int]
    by_review_status: dict[str, int]
    needs_review: int
    total_pages: int
    ocr_pages: int
    queue_depth: int
    jobs: dict[str, int]
    processing_p50_ms: float | None = None
    processing_p95_ms: float | None = None
    processing_count: int = 0
    findings_open: int
    findings_by_rule: dict[str, int]
    findings_by_severity: dict[str, int]
    top_suppliers: list[TopSupplierOut] = Field(default_factory=list)
    daily_volume: list[TimeseriesPoint] = Field(default_factory=list)
    generated_at: datetime


class StatsTimeseries(BaseModel):
    days: int
    points: list[TimeseriesPoint] = Field(default_factory=list)
    generated_at: datetime


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    type: str
    status: str
    attempt: int
    max_attempts: int
    queue: str
    worker: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    queued_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobList(BaseModel):
    items: list[JobOut] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class JobReprocessOut(BaseModel):
    source_job_id: uuid.UUID | None = None
    job_id: uuid.UUID
    document_id: uuid.UUID
    status: str


class ReprocessFailedOut(BaseModel):
    requeued: int
    jobs: list[JobReprocessOut] = Field(default_factory=list)


class EmbeddingsInfoOut(BaseModel):
    provider: str
    model: str
    dim: int


class RerankerInfoOut(BaseModel):
    provider: str
    model: str


class SearchLimitsOut(BaseModel):
    default_limit: int
    max_limit: int
    candidate_limit: int
    rrf_k: int
    rerank_top_k: int


class ValidationThresholdsOut(BaseModel):
    abs_tol: float
    rel_tol: float
    low_confidence: float
    low_ocr_quality: float
    low_ocr_mean_conf: float


class UploadLimitsOut(BaseModel):
    max_upload_mb: int
    max_files_per_request: int
    max_pdf_pages: int


class RenderLimitsOut(BaseModel):
    max_image_pixels: int
    ocr_render_dpi: int
    ocr_max_render_pixels: int
    page_image_default_dpi: int
    page_image_max_dpi: int


class AuthInfoOut(BaseModel):
    enabled: bool = False
    note: str


class LlmInfoOut(BaseModel):
    provider: str
    model: str
    api_style: str
    endpoint_host: str


class SystemInfoOut(BaseModel):
    """Non-secret runtime configuration exposed to the UI (never URLs/keys/tokens)."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "version": "0.2.0",
                    "environment": "development",
                    "extraction_mode": "auto",
                    "llm_model": "qwen3-4b-instruct-2507",
                    "llm": {
                        "provider": "openai_compatible",
                        "model": "qwen3-4b-instruct-2507",
                        "api_style": "chat_completions",
                        "endpoint_host": "127.0.0.1",
                    },
                    "embeddings": {
                        "provider": "fastembed",
                        "model": "google/embeddinggemma-300m",
                        "dim": 768,
                    },
                    "reranker": {
                        "provider": "fastembed",
                        "model": "BAAI/bge-reranker-base",
                    },
                    "search_limits": {
                        "default_limit": 20,
                        "max_limit": 100,
                        "candidate_limit": 500,
                        "rrf_k": 60,
                        "rerank_top_k": 25,
                    },
                    "validation_thresholds": {
                        "abs_tol": 0.02,
                        "rel_tol": 0.001,
                        "low_confidence": 0.7,
                        "low_ocr_quality": 0.6,
                        "low_ocr_mean_conf": 0.6,
                    },
                    "upload_limits": {
                        "max_upload_mb": 100,
                        "max_files_per_request": 50,
                        "max_pdf_pages": 1000,
                    },
                    "render_limits": {
                        "max_image_pixels": 80000000,
                        "ocr_render_dpi": 150,
                        "ocr_max_render_pixels": 20000000,
                        "page_image_default_dpi": 150,
                        "page_image_max_dpi": 200,
                    },
                    "auth": {"enabled": True, "note": "JWT access/refresh + API tokens"},
                }
            ]
        }
    )

    version: str
    environment: str
    extraction_mode: str
    llm_model: str
    llm: LlmInfoOut
    embeddings: EmbeddingsInfoOut
    reranker: RerankerInfoOut
    search_limits: SearchLimitsOut
    validation_thresholds: ValidationThresholdsOut
    upload_limits: UploadLimitsOut
    render_limits: RenderLimitsOut
    auth: AuthInfoOut


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any = None
    request_id: str


class ErrorEnvelope(BaseModel):
    error: ErrorBody


# --- auth / API tokens (Plan 6) ------------------------------------------------
class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=255, examples=["admin@ledgerlens.local"])
    password: str = Field(min_length=1, max_length=1024)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=10, max_length=4096)


class LogoutIn(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=4096)


class AuthUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str | None = None
    role: str


class TokenPairOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    refresh_expires_in: int
    user: AuthUserOut


class TokenCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=128, examples=["CI import script"])
    scopes: list[str] = Field(default_factory=lambda: ["read", "write"], max_length=10)
    expires_at: datetime | None = None


class TokenCreatedOut(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    token: str = Field(description="Shown once at creation; only the SHA-256 hash is stored")
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None = None
    expires_at: datetime | None = None


class TokenOut(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None = None
    expires_at: datetime | None = None
    revoked_at: datetime | None = None


class TokenListOut(BaseModel):
    tokens: list[TokenOut]


class LogoutOut(BaseModel):
    revoked: bool = True


class MeOut(AuthUserOut):
    pass


class AdminStatsOut(BaseModel):
    generated_at: datetime
    documents_by_status: dict[str, int]
    jobs_by_status: dict[str, int]
    users: int
    api_tokens: int


class LlmProviderSettingsOut(BaseModel):
    source: Literal["ui", "env"]
    base_url: str
    model: str
    api_style: str
    endpoint_host: str
    api_key_set: bool
    api_key_hint: str | None = None
    extra_headers_keys: list[str]
    session_id_set: bool
    encryption_configured: bool


class LlmProviderSettingsIn(BaseModel):
    base_url: str = Field(min_length=1, max_length=512)
    model: str = Field(min_length=1, max_length=256)
    api_style: str
    api_key: str | None = Field(default=None, max_length=2048)
    clear_api_key: bool = False
    extra_headers: dict[str, Any] | None = Field(default=None, max_length=32)
    session_id: str | None = Field(default=None, max_length=256)


class LlmProviderTestIn(BaseModel):
    base_url: str | None = Field(default=None, max_length=512)
    model: str | None = Field(default=None, max_length=256)
    api_style: str | None = None
    api_key: str | None = Field(default=None, max_length=2048)
    extra_headers: dict[str, Any] | None = Field(default=None, max_length=32)
    session_id: str | None = Field(default=None, max_length=256)


class LlmProviderTestOut(BaseModel):
    ok: bool
    error: str | None = None
    latency_ms: int
