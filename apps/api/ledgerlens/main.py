from __future__ import annotations

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware

from .api.routes import (
    admin,
    auth,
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
    tokens,
)
from .config import get_settings
from .errors import ApiError
from .observability.logging_config import configure_logging
from .observability.metrics import normalize_route, observe_request
from .rate_limit import client_ip, limiter, rate_bucket
from .schemas import ErrorEnvelope
from .security.auth import authenticate_token, require_auth
from .security.seed import seed_admin

logger = logging.getLogger(__name__)


def _error_response(
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    merged = {"X-Request-Id": request_id, **(headers or {})}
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
        headers=merged,
    )


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Seed the configured admin (idempotent); never block startup on a DB hiccup."""
    try:
        await run_in_threadpool(seed_admin)
    except Exception:  # noqa: BLE001 - seeding must never prevent the API from starting
        logger.warning("Admin seeding skipped", exc_info=True)
    yield


def _request_id(request: Request) -> str:
    value = getattr(request.state, "request_id", None)
    return str(value) if value else uuid.uuid4().hex[:16]


def _identity_key(request: Request, trust_proxy: bool, bucket: str) -> str:
    from .rate_limit import identity_key

    peer = request.client.host if request.client else None
    ip = client_ip(dict(request.headers), peer, trust_proxy)
    # The login bucket is keyed by trusted client IP only: an attacker can attach an
    # arbitrary Bearer header, which must never yield a fresh brute-force bucket.
    if bucket == "login":
        return f"ip:{ip}"
    return identity_key(request.headers.get("authorization"), ip)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    app = FastAPI(
        title="LedgerLens API",
        version=settings.version,
        description=(
            "AI-powered document intelligence: multi-format ingestion, local OCR/LLM extraction "
            "with evidence, validation findings and corrections, hybrid search (BM25 + pgvector "
            "+ RRF + rerank), cross-document reconciliation, exports, stats, jobs and SSE."
        ),
        lifespan=_lifespan,
        openapi_tags=[
            {"name": "health", "description": "Liveness/readiness probes."},
            {
                "name": "auth",
                "description": "JWT login/refresh/logout and API token management.",
            },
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
    async def rate_limit_middleware(request: Request, call_next: Any) -> Any:
        """Redis sliding-window limiter (login/upload/default buckets)."""
        current = get_settings()
        path = request.url.path
        if (
            not current.rate_limit_enabled
            or request.method == "OPTIONS"
            or path in {"/health", "/ready"}
        ):
            return await call_next(request)
        bucket, limit = rate_bucket(request.method, path, current)
        identity = _identity_key(request, current.rate_limit_trust_proxy, bucket)
        verdict = await run_in_threadpool(
            limiter.check, identity, bucket, limit, current.rate_limit_window_s
        )
        if not verdict.allowed:
            return _error_response(
                429,
                "RATE_LIMITED",
                "Too many requests; retry shortly",
                _request_id(request),
                headers={
                    "Retry-After": str(verdict.retry_after_s),
                    "X-RateLimit-Limit": str(verdict.limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(verdict.limit)
        response.headers["X-RateLimit-Remaining"] = str(verdict.remaining)
        return response

    @app.middleware("http")
    async def docs_guard(request: Request, call_next: Any) -> Any:
        """Gate the built-in docs/OpenAPI routes when auth is enabled (spec FR-4.6)."""
        if get_settings().auth_disabled or request.url.path not in {
            "/docs",
            "/redoc",
            "/openapi.json",
        }:
            return await call_next(request)
        header = request.headers.get("authorization", "")
        scheme, _, raw = header.partition(" ")
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]

        def _valid() -> bool:
            from .db import get_sessionmaker

            try:
                with get_sessionmaker()() as session:
                    authenticate_token(session, raw)
                return True
            except Exception:  # noqa: BLE001 - any failure is an auth failure
                return False

        if scheme.lower() == "bearer" and raw and await run_in_threadpool(_valid):
            return await call_next(request)
        return _error_response(
            401,
            "UNAUTHENTICATED",
            "Authentication required",
            request_id,
            headers={"WWW-Authenticate": "Bearer"},
        )

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next: Any) -> Any:
        """Record Prometheus request count + latency by method/route template/status."""
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            route: Any = request.scope.get("route")
            template = getattr(route, "path", None) or normalize_route(request.url.path)
            observe_request(
                request.method, template, status_code, time.perf_counter() - started
            )

    @app.middleware("http")
    async def request_context(request: Request, call_next: Any) -> Any:
        """Single source of the request id; guarantees the error envelope on unhandled errors."""
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception:  # noqa: BLE001 - last-resort boundary: never leak a raw 500
            logger.exception("Unhandled error on %s %s", request.method, request.url.path)
            response = _error_response(
                500, "INTERNAL_ERROR", "Internal server error", request_id
            )
            status_code = 500
        else:
            response.headers["X-Request-Id"] = request_id
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault(
                "Referrer-Policy", "strict-origin-when-cross-origin"
            )
            if "Cache-Control" not in response.headers:
                response.headers["Cache-Control"] = "no-store"
        finally:
            logger.info(
                "http_request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )
            structlog.contextvars.clear_contextvars()
        return response

    # Added after request_context so CORS wraps it (CORS headers present on every response).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-Id"],
    )
    app.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=5)

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(
            exc.status_code,
            exc.code,
            exc.message,
            _request_id(request),
            exc.details,
            headers=exc.headers,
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
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(tokens.router)
    protected = [Depends(require_auth)]
    app.include_router(documents.router, dependencies=protected)
    app.include_router(content.router, dependencies=protected)
    app.include_router(extraction.router, dependencies=protected)
    app.include_router(search.router, dependencies=protected)
    app.include_router(reconciliations.router, dependencies=protected)
    app.include_router(exports.router, dependencies=protected)
    app.include_router(stats.router, dependencies=protected)
    app.include_router(jobs.router, dependencies=protected)
    app.include_router(events.router, dependencies=protected)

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
