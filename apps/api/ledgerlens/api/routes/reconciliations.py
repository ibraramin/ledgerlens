"""Reconciliation endpoints: manual pair, auto-match spreadsheets↔invoices, list."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...db import get_db
from ...errors import ApiError
from ...models import Batch, Document, DocumentStatus, Reconciliation
from ...pipeline.reconcile import (
    create_reconciliation,
    find_auto_matches,
)
from ...pipeline.validation_service import revalidate_document
from ...schemas import (
    AutoReconcileIn,
    AutoReconcileOut,
    ReconciliationIn,
    ReconciliationList,
    ReconciliationOut,
)

router = APIRouter(prefix="/api/v1", tags=["reconcile"])


def _completed_doc(db: Session, document_id: uuid.UUID, role: str) -> Document:
    doc = db.get(Document, document_id)
    if doc is None:
        raise ApiError(404, "NOT_FOUND", f"{role} document not found")
    if doc.status != DocumentStatus.COMPLETED:
        raise ApiError(
            409,
            "WRONG_STATE",
            f"{role} document is '{doc.status}'; only completed documents can be reconciled",
        )
    return doc


def _validate_batch_id(db: Session, batch_id: uuid.UUID | None) -> None:
    if batch_id is not None and db.get(Batch, batch_id) is None:
        raise ApiError(404, "BATCH_NOT_FOUND", "Batch not found")


@router.post(
    "/reconciliations",
    response_model=ReconciliationOut,
    summary="Reconcile a pair of documents/records",
)
def reconcile_pair(
    body: ReconciliationIn, db: Session = Depends(get_db)
) -> ReconciliationOut:
    if body.source_document_id == body.target_document_id and (
        body.source_record_index == body.target_record_index
    ):
        raise ApiError(422, "SAME_DOCUMENT", "Source and target records must differ")
    source_doc = _completed_doc(db, body.source_document_id, "Source")
    _completed_doc(db, body.target_document_id, "Target")
    _validate_batch_id(db, body.batch_id)
    try:
        row = create_reconciliation(
            db,
            source_document_id=body.source_document_id,
            target_document_id=body.target_document_id,
            source_record_index=body.source_record_index,
            target_record_index=body.target_record_index,
            batch_id=body.batch_id,
            created_by="user",
        )
    except LookupError as exc:
        raise ApiError(404, "RECORD_NOT_FOUND", "Document record or version not found") from exc
    revalidate_document(db, source_doc, actor="user")
    db.commit()
    db.refresh(row)
    return ReconciliationOut.model_validate(row)


@router.post(
    "/reconciliations/auto",
    response_model=AutoReconcileOut,
    summary="Auto-match spreadsheet records to invoice documents",
)
def reconcile_auto(
    body: Annotated[AutoReconcileIn | None, Body()] = None,
    db: Session = Depends(get_db),
) -> AutoReconcileOut:
    settings = get_settings()
    batch_id = body.batch_id if body is not None else None
    _validate_batch_id(db, batch_id)
    try:
        matches = find_auto_matches(db, batch_id=batch_id, settings=settings)
    except LookupError as exc:
        raise ApiError(404, "BATCH_NOT_FOUND", "Batch not found") from exc
    created_rows: list[Reconciliation] = []
    source_docs: dict[uuid.UUID, Document] = {}
    for source_record, target_record in matches:
        source_doc = db.get(Document, source_record.document_id)
        if source_doc is None:
            continue
        row = create_reconciliation(
            db,
            source_document_id=source_record.document_id,
            target_document_id=target_record.document_id,
            source_record_index=source_record.record_index,
            target_record_index=target_record.record_index,
            batch_id=batch_id,
            created_by="auto",
            settings=settings,
        )
        created_rows.append(row)
        source_docs[source_doc.id] = source_doc
    for source_doc in source_docs.values():
        revalidate_document(db, source_doc, actor="user")
    db.commit()
    for row in created_rows:
        db.refresh(row)
    return AutoReconcileOut(
        created=len(created_rows),
        reconciliation_ids=[row.id for row in created_rows],
        reconciliations=[ReconciliationOut.model_validate(row) for row in created_rows],
    )


@router.get(
    "/reconciliations",
    response_model=ReconciliationList,
    summary="List reconciliation reports",
)
def list_reconciliations(
    db: Session = Depends(get_db),
    document_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Annotated[
        Literal["matched", "mismatched", "partial", "error"] | None, Query()
    ] = None,
    batch_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReconciliationList:
    conditions = []
    if document_id is not None:
        conditions.append(
            or_(
                Reconciliation.source_document_id == document_id,
                Reconciliation.target_document_id == document_id,
            )
        )
    if status is not None:
        conditions.append(Reconciliation.status == status)
    if batch_id is not None:
        conditions.append(Reconciliation.batch_id == batch_id)
    count_stmt = select(func.count()).select_from(Reconciliation)
    rows_stmt = (
        select(Reconciliation)
        .order_by(Reconciliation.created_at.desc(), Reconciliation.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if conditions:
        count_stmt = count_stmt.where(*conditions)
        rows_stmt = rows_stmt.where(*conditions)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(rows_stmt).all()
    return ReconciliationList(
        items=[ReconciliationOut.model_validate(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


__all__ = ["router"]
