from __future__ import annotations

from fastapi import APIRouter, Response
from sqlalchemy import text

from ...config import get_settings
from ...db import get_engine

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "ledgerlens", "version": get_settings().version}


@router.get("/ready")
def ready(response: Response) -> dict[str, object]:
    checks: dict[str, bool] = {"database": False}
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = True
    except Exception:  # noqa: BLE001 - readiness probe must never raise
        pass
    ok = all(checks.values())
    if not ok:
        response.status_code = 503
    return {"status": "ready" if ok else "not_ready", "checks": checks}
