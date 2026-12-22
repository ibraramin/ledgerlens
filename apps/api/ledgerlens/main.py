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

from .api.routes import documents, extraction, health
from .config import get_settings
from .errors import ApiError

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
            "AI-powered document intelligence — Plan 1 walking skeleton "
            "(PDF upload → text extraction → deterministic invoice extraction → validation)."
        ),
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
    app.include_router(extraction.router)
    return app


app = create_app()
