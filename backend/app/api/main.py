"""FastAPI application factory.

    uvicorn app.api.main:app            (uses DATABASE_URL from env / .env)

Hardening: request-body cap enforced while streaming (chunked uploads cannot bypass it), uniform error
bodies without internals or input echo, security headers, request IDs, no-store caching.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .. import __version__
from ..services.errors import ServiceError
from ..settings import Settings, get_settings
from ..storage.db import Database
from ..storage.objects import ObjectStore
from .deps import Container, RateLimiter
from .routes import router

log = logging.getLogger("vericlaim.api")


class BodyLimit:
    """Reject request bodies larger than `max_bytes`, counting bytes as they arrive."""

    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > self.max_bytes:
            return await _too_large(scope, send)
        seen = 0

        async def limited() -> Message:
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > self.max_bytes:
                    raise _BodyTooLarge
            return msg

        try:
            await self.app(scope, limited, send)
        except _BodyTooLarge:
            await _too_large(scope, send)


class _BodyTooLarge(Exception):
    pass


async def _too_large(scope: Scope, send: Send) -> None:
    resp = JSONResponse(status_code=413, content={"error": {"code": "payload_too_large",
                                                            "message": "request body exceeds the upload limit",
                                                            "request_id": "-"}})
    await resp(scope, None, send)  # type: ignore[arg-type]


def _error(request: Request, status: int, code: str, message: str) -> JSONResponse:
    rid = getattr(request.state, "request_id", "-")
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message[:300],
                                                               "request_id": rid}})


def create_app(settings: Settings | None = None, database: Database | None = None,
               store: ObjectStore | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="VeriClaim API", version=__version__,
        description="Evidence-grounded synthetic auto-claim processing. Every decision is backed by a frozen, "
                    "validated EvidenceStore; human decisions are recorded alongside, never over, automated ones.",
    )
    app.state.container = Container(settings=settings, database=database or Database(settings.database_url or ""),
                                    store=store or ObjectStore(settings.object_store_root))
    app.state.limiter = RateLimiter(settings.rate_limit_per_minute)
    app.include_router(router)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        request.state.request_id = uuid.uuid4().hex[:16]
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError):
        return _error(request, exc.status, exc.code, exc.detail or exc.code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Field locations and messages only; never echo the submitted values back.
        fields = ["/".join(str(p) for p in e.get("loc", ())) + ": " + e.get("msg", "") for e in exc.errors()[:5]]
        return _error(request, 422, "invalid_request", "; ".join(fields))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return _error(request, exc.status_code, code, code.replace("_", " "))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        log.error("unhandled %s request_id=%s", type(exc).__name__, getattr(request.state, "request_id", "-"))
        return _error(request, 500, "internal_error", "internal error")

    max_bytes = settings.max_request_mib * 1024 * 1024 + 64 * 1024  # multipart overhead
    app.add_middleware(BodyLimit, max_bytes=max_bytes)
    return app


def __getattr__(name: str):  # lazy `app` so importing this module never needs a database
    if name == "app":
        return create_app()
    raise AttributeError(name)
