"""Pydantic API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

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
