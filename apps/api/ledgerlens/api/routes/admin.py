"""Admin-only operational counters (Plan 6: admin stats)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...db import get_db
from ...models import ApiToken, Document, Job, User
from ...schemas import AdminStatsOut
from ...security.auth import Principal, require_admin

router = APIRouter(prefix="/api/v1/admin", tags=["system"])


@router.get(
    "/stats",
    response_model=AdminStatsOut,
    summary="Admin-only operational counters (documents, jobs, users, tokens)",
)
def admin_stats(
    _principal: Principal = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminStatsOut:
    documents = {
        str(status): int(count)
        for status, count in db.execute(
            select(Document.status, func.count()).group_by(Document.status)
        ).all()
    }
    jobs = {
        str(status): int(count)
        for status, count in db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    }
    return AdminStatsOut(
        generated_at=datetime.now(UTC),
        documents_by_status=documents,
        jobs_by_status=jobs,
        users=int(db.scalar(select(func.count()).select_from(User)) or 0),
        api_tokens=int(db.scalar(select(func.count()).select_from(ApiToken)) or 0),
    )
