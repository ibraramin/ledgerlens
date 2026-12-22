from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api.routes import documents, health
from .config import get_settings
from .errors import ApiError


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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        response.headers["X-Request-Id"] = request_id
        return response

    def _error_response(
        status_code: int,
        code: str,
        message: str,
        request: Request,
        details: Any = None,
    ) -> JSONResponse:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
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

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(exc.status_code, exc.code, exc.message, request, exc.details)

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(exc.status_code, "HTTP_ERROR", str(exc.detail), request)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _error_response(
            422,
            "VALIDATION_ERROR",
            "Request validation failed",
            request,
            details=jsonable_encoder(exc.errors())[:10],
        )

    app.include_router(health.router)
    app.include_router(documents.router)
    return app


app = create_app()
