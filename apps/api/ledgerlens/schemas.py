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
