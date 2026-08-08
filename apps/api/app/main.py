"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.ai.router import router as ai_router
from app.analytics.router import router as analytics_router
from app.audit.router import router as audit_router
from app.auth.router import router as auth_router
from app.connections.oauth_router import router as connections_oauth_router
from app.connections.router import router as connections_router
from app.core.bus import bus
from app.core.config import settings
from app.core.db import Capabilities, detect_capabilities, dispose_engine
from app.core.deps import RequireViewer
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import (
    RateLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.events.router import router as events_router
from app.exports.router import router as exports_router
from app.messages.router import router as messages_router
from app.search.router import router as search_router
from app.sessions.router import event_router as sessions_event_router
from app.sessions.router import router as sessions_router
from app.sources.router import router as sources_router
from app.sources.router import session_router as sources_session_router
from app.users.router import router as users_router
from app.websocket.router import router as websocket_router

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    log.info("starting %s v%s (%s)", settings.app_name, __version__, settings.environment)
    await detect_capabilities()
    await bus.start()
    yield
    await bus.stop()
    await dispose_engine()
    log.info("shutdown complete")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "Internal social intelligence platform for Tesseract Esports — collects, "
            "monitors, searches, analyses and summarises broadcast chat."
        ),
        docs_url=f"{settings.api_prefix}/docs",
        redoc_url=None,
        openapi_url=f"{settings.api_prefix}/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["x-request-id", "content-disposition"],
    )

    register_exception_handlers(app)

    api = APIRouter(prefix=settings.api_prefix)
    api.include_router(auth_router)
    api.include_router(users_router)
    api.include_router(events_router)
    api.include_router(sessions_router)
    api.include_router(sessions_event_router)
    api.include_router(sources_router)
    api.include_router(sources_session_router)
    # OAuth routes first: /connections/oauth/... must not be captured by
    # /connections/{connection_id}.
    api.include_router(connections_oauth_router)
    api.include_router(connections_router)
    # Search first: /messages/search must not be captured by /messages/{message_id}.
    api.include_router(search_router)
    api.include_router(messages_router)
    api.include_router(analytics_router)
    api.include_router(ai_router)
    api.include_router(exports_router)
    api.include_router(audit_router)

    @api.get("/system/capabilities", tags=["system"], summary="Runtime capabilities")
    async def capabilities(_: RequireViewer) -> dict[str, Any]:
        return {
            "version": __version__,
            "environment": settings.environment,
            **Capabilities.as_dict(),
        }

    app.include_router(api)
    app.include_router(websocket_router)

    @app.get("/health", tags=["system"], summary="Liveness probe")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/ready", tags=["system"], summary="Readiness probe")
    async def ready() -> dict[str, Any]:
        from sqlalchemy import text

        from app.core.db import engine

        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            database = "ok"
        except Exception as exc:  # pragma: no cover - probe path
            log.warning("readiness check failed: %s", exc)
            database = "unavailable"
        return {
            "status": "ok" if database == "ok" else "degraded",
            "database": database,
            "pgvector": Capabilities.pgvector,
        }

    return app


app = create_app()
