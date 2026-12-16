import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.account import router as account_router
from app.applications import router as applications_router
from app.auth import router as auth_router
from app.config import production_problems, settings
from app.db import SessionLocal, engine
from app.discovery import scheduler_loop
from app.discovery_api import router as discovery_router
from app.documents import router as documents_router
from app.exports import router as exports_router
from app.insights_api import router as insights_router
from app.jobs import router as jobs_router
from app.logging_config import configure_logging
from app.matching import router as matching_router
from app.profile import router as profile_router
from app.resumes import router as resumes_router
from app.retention import purge_expired
from app.tailoring import router as tailoring_router

access_logger = logging.getLogger("app.access")
logger = logging.getLogger(__name__)
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    if settings.environment == "production":
        problems = production_problems(settings)
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))
    if settings.upload_retention_days > 0:
        try:
            with SessionLocal() as db:
                purged = purge_expired(db, settings.upload_retention_days)
            logger.info("retention purge removed %s upload(s)", purged)
        except Exception as exc:
            logger.error("retention purge failed: %s", type(exc).__name__)
    task = asyncio.create_task(scheduler_loop()) if settings.discovery_enabled else None
    try:
        yield
    finally:
        if task:
            task.cancel()


def _harden(headers: MutableHeaders) -> None:
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "no-referrer")
    headers.setdefault("Cache-Control", "no-store")
    if settings.cookie_secure:
        headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")


class GuardMiddleware:
    """Origin check for state-changing requests, security headers, request id, access log.

    Plain ASGI middleware (not BaseHTTPMiddleware) so background tasks are unaffected."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        request_id = uuid.uuid4().hex[:16]
        method = scope["method"]
        origin = Headers(scope=scope).get("origin")
        seen: dict[str, int] = {}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                seen["status"] = message["status"]
                headers = MutableHeaders(scope=message)
                _harden(headers)
                headers["X-Request-ID"] = request_id
            await send(message)

        if method in UNSAFE_METHODS and origin and origin not in settings.cors_origin_list:
            blocked = JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
            await blocked(scope, receive, send_wrapper)
        else:
            await self.app(scope, receive, send_wrapper)

        access_logger.info(
            "request",
            extra={
                "request_id": request_id,
                "method": method,
                "path": scope["path"],
                "status": seen.get("status", 0),
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )


def create_app() -> FastAPI:
    app = FastAPI(
        title="Job Search & Resume Assistant",
        version="0.2.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.enable_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.enable_docs else None,
    )
    # GuardMiddleware first, CORSMiddleware LAST: Starlette applies middleware in reverse
    # order, so the last one added is the outermost. That way the 403 GuardMiddleware
    # returns for a foreign Origin still carries CORS headers (SonarQube python:S8414).
    app.add_middleware(GuardMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )

    # Tracing is attached after the app exists (FastAPI instrumentation needs the instance) and
    # before any request is served. if setup_tracing raises, the API still starts: the function
    # swallows its own failures, and this guard is the second layer.
    try:
        from app.telemetry import setup_tracing

        setup_tracing(app, engine)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).warning("tracing not enabled", exc_info=True)

    for router in (
        auth_router,
        account_router,
        resumes_router,
        profile_router,
        jobs_router,
        matching_router,
        tailoring_router,
        exports_router,
        applications_router,
        discovery_router,
        insights_router,
        documents_router,
    ):
        app.include_router(router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(503, "Database unavailable") from exc
        return {"status": "ready"}

    return app


app = create_app()
