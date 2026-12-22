from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api.routes import (
    content,
    documents,
    events,
    exports,
    extraction,
    health,
    jobs,
    reconciliations,
    search,
    stats,
)
from .config import get_settings
from .errors import ApiError
from .schemas import ErrorEnvelope

logger = logging.getLogger(__name__)


def _error_response(
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details: Any = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details,
                "request_id": request_id,
            }
        },
        headers={"X-Request-Id": request_id},
    )


def _request_id(request: Request) -> str:
    value = getattr(request.state, "request_id", None)
    return str(value) if value else uuid.uuid4().hex[:16]


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="LedgerLens API",
        version=settings.version,
        description=(
            "AI-powered document intelligence: multi-format ingestion, local OCR/LLM extraction "
            "with evidence, validation findings and corrections, hybrid search (BM25 + pgvector "
            "+ RRF + rerank), cross-document reconciliation, exports, stats, jobs and SSE."
        ),
        openapi_tags=[
            {"name": "health", "description": "Liveness/readiness probes."},
            {
                "name": "system",
                "description": "Liveness/readiness probes and non-secret runtime info.",
            },
            {
                "name": "documents",
                "description": "Upload, list, detail, pages, text and corrections.",
            },
            {"name": "search", "description": "Keyword, semantic and hybrid document search."},
            {
                "name": "reconcile",
                "description": "Pairwise and automatic cross-document reconciliation.",
            },
            {"name": "exports", "description": "Filtered JSON/CSV/XLSX exports."},
            {"name": "stats", "description": "Dashboard KPIs and daily timeseries."},
            {"name": "jobs", "description": "Processing jobs, failures and reprocessing."},
            {"name": "events", "description": "Server-Sent Events progress stream."},
        ],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next: Any) -> Any:
        """Single source of the request id; guarantees the error envelope on unhandled errors."""
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001 - last-resort boundary: never leak a raw 500
            logger.exception("Unhandled error on %s %s", request.method, request.url.path)
            return _error_response(500, "INTERNAL_ERROR", "Internal server error", request_id)
        response.headers["X-Request-Id"] = request_id
        return response

    # Added after request_context so CORS wraps it (CORS headers present on every response).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-Id"],
    )

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(
            exc.status_code, exc.code, exc.message, _request_id(request), exc.details
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return _error_response(
            exc.status_code, "HTTP_ERROR", str(exc.detail), _request_id(request)
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _error_response(
            422,
            "VALIDATION_ERROR",
            "Request validation failed",
            _request_id(request),
            details=jsonable_encoder(exc.errors())[:10],
        )

    app.include_router(health.router)
    app.include_router(documents.router)
    app.include_router(content.router)
    app.include_router(extraction.router)
    app.include_router(search.router)
    app.include_router(reconciliations.router)
    app.include_router(exports.router)
    app.include_router(stats.router)
    app.include_router(jobs.router)
    app.include_router(events.router)

    original_openapi = app.openapi

    def custom_openapi() -> dict[str, Any]:
        """Document the shared error envelope + drop FastAPI's default 422 shape."""
        if app.openapi_schema is not None:
            return app.openapi_schema
        schema = original_openapi()
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        error_schema = ErrorEnvelope.model_json_schema(
            ref_template="#/components/schemas/{model}"
        )
        defs = error_schema.pop("$defs", {})
        if isinstance(defs, dict):
            components.update(defs)
        components["ErrorEnvelope"] = error_schema
        validation_example = {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Request validation failed",
                "details": [],
                "request_id": "abc123def456",
            }
        }
        default_example = {
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "Internal server error",
                "details": None,
                "request_id": "abc123def456",
            }
        }
        for path_item in schema.get("paths", {}).values():
            if not isinstance(path_item, dict):
                continue
            for method, operation in path_item.items():
                if method not in {
                    "get",
                    "post",
                    "put",
                    "patch",
                    "delete",
                    "options",
                    "head",
                    "trace",
                } or not isinstance(operation, dict):
                    continue
                responses = operation.setdefault("responses", {})
                if "422" in responses:
                    responses["422"] = {
                        "description": "Validation error envelope",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/ErrorEnvelope"
                                },
                                "example": validation_example,
                            }
                        },
                    }
                responses.setdefault(
                    "default",
                    {
                        "description": "Shared error envelope",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ErrorEnvelope"},
                                "example": default_example,
                            }
                        },
                    },
                )
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
    return app


app = create_app()
