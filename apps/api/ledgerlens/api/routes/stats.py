"""Operational/document statistics with short-TTL Redis caching (Plan 4)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ...cache import cache_get_json, cache_set_json
from ...config import get_settings
from ...db import get_db
from ...models import (
    Document,
    DocumentPage,
    DocumentStatus,
    InvoiceRecord,
    Job,
    ValidationFinding,
)
from ...schemas import StatsOverview, StatsTimeseries, TimeseriesPoint, TopSupplierOut

router = APIRouter(prefix="/api/v1", tags=["stats"])


def _counts(session: Session, column: Any, model: Any) -> dict[str, int]:
    rows = session.execute(
        select(column, func.count()).select_from(model).group_by(column)
    ).all()
    return {str(key) if key is not None else "unknown": int(str(value)) for key, value in rows}


def _daily_points(session: Session, days: int) -> list[TimeseriesPoint]:
    today = datetime.now(UTC).date()
    start_day = today - timedelta(days=days - 1)
    start_dt = datetime.combine(start_day, time.min, tzinfo=UTC)
    day_expr = func.date(func.timezone("UTC", Document.created_at))
    completed_expr = func.sum(case((Document.status == DocumentStatus.COMPLETED, 1), else_=0))
    failed_expr = func.sum(case((Document.status == DocumentStatus.FAILED, 1), else_=0))
    pages_expr = func.coalesce(
        func.sum(func.coalesce(Document.page_count, Document.sheet_count, 0)), 0
    )
    doc_rows = session.execute(
        select(
            day_expr,
            func.count(),
            completed_expr,
            failed_expr,
            pages_expr,
        )
        .where(Document.created_at >= start_dt)
        .group_by(day_expr)
    ).all()
    doc_map = {
        (row[0].isoformat() if isinstance(row[0], date) else str(row[0])): (
            int(row[1] or 0),
            int(row[2] or 0),
            int(row[3] or 0),
            int(row[4] or 0),
        )
        for row in doc_rows
    }
    finding_day = func.date(func.timezone("UTC", ValidationFinding.created_at))
    finding_rows = session.execute(
        select(finding_day, func.count())
        .where(ValidationFinding.created_at >= start_dt)
        .group_by(finding_day)
    ).all()
    finding_map = {
        (row[0].isoformat() if isinstance(row[0], date) else str(row[0])): int(row[1] or 0)
        for row in finding_rows
    }
    points: list[TimeseriesPoint] = []
    for offset in range(days):
        day = (start_day + timedelta(days=offset)).isoformat()
        documents, completed, failed, pages = doc_map.get(day, (0, 0, 0, 0))
        points.append(
            TimeseriesPoint(
                date=day,
                documents=documents,
                completed=completed,
                failed=failed,
                pages=pages,
                findings_created=finding_map.get(day, 0),
            )
        )
    return points


def _build_overview(session: Session) -> StatsOverview:
    total_documents = int(session.scalar(select(func.count()).select_from(Document)) or 0)
    needs_review = int(
        session.scalar(
            select(func.count()).select_from(Document).where(Document.needs_review.is_(True))
        )
        or 0
    )
    total_pages = int(session.scalar(select(func.count()).select_from(DocumentPage)) or 0)
    ocr_pages = int(session.scalar(select(func.coalesce(func.sum(Document.ocr_pages), 0))) or 0)
    jobs = _counts(session, Job.status, Job)
    queue_depth = int(jobs.get("queued", 0) + jobs.get("running", 0))
    median_row = session.execute(
        select(
            func.percentile_cont(0.5).within_group(Document.processing_ms.asc()),
            func.percentile_cont(0.95).within_group(Document.processing_ms.asc()),
            func.count(),
        ).where(Document.processing_ms.is_not(None))
    ).one()
    findings_open = int(
        session.scalar(
            select(func.count())
            .select_from(ValidationFinding)
            .where(ValidationFinding.status == "open")
        )
        or 0
    )
    by_rule = {
        str(code): int(count)
        for code, count in session.execute(
            select(ValidationFinding.rule_code, func.count())
            .where(ValidationFinding.status == "open")
            .group_by(ValidationFinding.rule_code)
            .order_by(func.count().desc(), ValidationFinding.rule_code.asc())
        ).all()
    }
    by_severity = {
        str(severity): int(count)
        for severity, count in session.execute(
            select(ValidationFinding.severity, func.count())
            .where(ValidationFinding.status == "open")
            .group_by(ValidationFinding.severity)
        ).all()
    }
    supplier_rows = session.execute(
        select(
            InvoiceRecord.supplier_name,
            func.count(func.distinct(InvoiceRecord.document_id)),
            func.coalesce(func.sum(InvoiceRecord.total), 0),
        )
        .where(InvoiceRecord.supplier_name.is_not(None))
        .group_by(InvoiceRecord.supplier_name)
        .order_by(
            func.count(func.distinct(InvoiceRecord.document_id)).desc(),
            InvoiceRecord.supplier_name.asc(),
        )
        .limit(10)
    ).all()
    top_suppliers = [
        TopSupplierOut(
            supplier=str(name), documents=int(count), total=float(total or 0)
        )
        for name, count, total in supplier_rows
    ]
    return StatsOverview(
        total_documents=total_documents,
        by_status=_counts(session, Document.status, Document),
        by_type=_counts(session, Document.doc_type, Document),
        by_review_status=_counts(session, Document.review_status, Document),
        needs_review=needs_review,
        total_pages=total_pages,
        ocr_pages=ocr_pages,
        queue_depth=queue_depth,
        jobs=jobs,
        processing_p50_ms=float(median_row[0]) if median_row[0] is not None else None,
        processing_p95_ms=float(median_row[1]) if median_row[1] is not None else None,
        processing_count=int(median_row[2] or 0),
        findings_open=findings_open,
        findings_by_rule=by_rule,
        findings_by_severity=by_severity,
        top_suppliers=top_suppliers,
        daily_volume=_daily_points(session, 14),
        generated_at=datetime.now(UTC),
    )


@router.get(
    "/stats/overview",
    response_model=StatsOverview,
    summary="Dashboard KPIs and counts",
)
def stats_overview(db: Session = Depends(get_db)) -> StatsOverview:
    settings = get_settings()
    cached = cache_get_json("stats:overview")
    if isinstance(cached, dict):
        try:
            return StatsOverview.model_validate(cached)
        except Exception:  # noqa: BLE001 - stale/corrupt cache falls through to DB
            pass
    payload = _build_overview(db)
    cache_set_json("stats:overview", payload.model_dump(mode="json"), settings.stats_cache_ttl_s)
    return payload


@router.get(
    "/stats/timeseries",
    response_model=StatsTimeseries,
    summary="Daily document/finding volume timeseries",
)
def stats_timeseries(
    db: Session = Depends(get_db),
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> StatsTimeseries:
    settings = get_settings()
    key = f"stats:timeseries:{days}"
    cached = cache_get_json(key)
    if isinstance(cached, dict):
        try:
            return StatsTimeseries.model_validate(cached)
        except Exception:  # noqa: BLE001
            pass
    payload = StatsTimeseries(
        days=days,
        points=_daily_points(db, days),
        generated_at=datetime.now(UTC),
    )
    cache_set_json(key, payload.model_dump(mode="json"), settings.stats_cache_ttl_s)
    return payload


__all__ = ["router"]
