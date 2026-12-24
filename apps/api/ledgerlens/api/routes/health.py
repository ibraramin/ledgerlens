from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from ...ai.llm_config import resolve_llm_config
from ...config import (
    get_settings,
    llm_endpoint_host,
    normalize_llm_api_style,
)
from ...db import get_db, get_engine
from ...observability.metrics import CONTENT_TYPE_LATEST, render_metrics
from ...schemas import (
    AuthInfoOut,
    EmbeddingsInfoOut,
    LlmInfoOut,
    RenderLimitsOut,
    RerankerInfoOut,
    SearchLimitsOut,
    SystemInfoOut,
    UploadLimitsOut,
    ValidationThresholdsOut,
)
from ...security.auth import require_metrics_access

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


@router.get(
    "/api/v1/system/info",
    response_model=SystemInfoOut,
    summary="Non-secret runtime configuration (models, limits, thresholds)",
)
def system_info() -> SystemInfoOut:
    settings = get_settings()
    llm_cfg = resolve_llm_config(settings)
    return SystemInfoOut(
        version=settings.version,
        environment=settings.environment,
        extraction_mode=settings.extraction_mode,
        llm_model=llm_cfg.model,
        llm=LlmInfoOut(
            provider="openai_compatible",
            model=llm_cfg.model,
            api_style=normalize_llm_api_style(llm_cfg.api_style),
            endpoint_host=llm_endpoint_host(llm_cfg.base_url),
        ),
        embeddings=EmbeddingsInfoOut(
            provider=settings.embeddings_provider,
            model=settings.embeddings_model,
            dim=settings.embeddings_dim,
        ),
        reranker=RerankerInfoOut(
            provider=settings.reranker_provider,
            model=settings.reranker_model,
        ),
        search_limits=SearchLimitsOut(
            default_limit=settings.search_default_limit,
            max_limit=settings.search_max_limit,
            candidate_limit=settings.search_candidate_limit,
            rrf_k=settings.rrf_k,
            rerank_top_k=settings.reranker_top_k,
        ),
        validation_thresholds=ValidationThresholdsOut(
            abs_tol=settings.validation_abs_tol,
            rel_tol=settings.validation_rel_tol,
            low_confidence=settings.low_confidence_threshold,
            low_ocr_quality=settings.low_ocr_quality_threshold,
            low_ocr_mean_conf=settings.low_ocr_mean_conf_threshold,
        ),
        upload_limits=UploadLimitsOut(
            max_upload_mb=settings.max_upload_mb,
            max_files_per_request=settings.max_files_per_request,
            max_pdf_pages=settings.max_pdf_pages,
        ),
        render_limits=RenderLimitsOut(
            max_image_pixels=settings.max_image_pixels,
            ocr_render_dpi=settings.ocr_render_dpi,
            ocr_max_render_pixels=settings.ocr_max_render_pixels,
            page_image_default_dpi=settings.page_image_default_dpi,
            page_image_max_dpi=settings.page_image_max_dpi,
        ),
        auth=AuthInfoOut(
            enabled=not settings.auth_disabled,
            note=(
                "JWT access/refresh + API tokens"
                if not settings.auth_disabled
                else "auth disabled by LL_AUTH_DISABLED"
            ),
        ),
    )


@router.get(
    "/metrics",
    response_class=Response,
    summary="Prometheus metrics (LL_METRICS_TOKEN or an authenticated principal)",
)
def metrics(
    db: Session = Depends(get_db),
    _access: None = Depends(require_metrics_access),
) -> Response:
    return Response(content=render_metrics(db), media_type=CONTENT_TYPE_LATEST)
