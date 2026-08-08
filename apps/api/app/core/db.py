"""Async engine, session factory and runtime capability detection."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings

log = logging.getLogger(__name__)

_IS_POSTGRES = settings.database_url.startswith("postgresql")

_engine_kwargs: dict[str, object] = {"echo": settings.db_echo}
if _IS_POSTGRES:
    _engine_kwargs.update(
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
        # Server-side statement caching misbehaves behind transaction poolers.
        connect_args={"statement_cache_size": 0},
    )

engine: AsyncEngine = create_async_engine(settings.database_url, **_engine_kwargs)

SessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine, expire_on_commit=False, autoflush=False
)


class Capabilities:
    """Optional features resolved once at startup."""

    pgvector: bool = False
    postgres: bool = _IS_POSTGRES
    embedding_dim: int = settings.embedding_dim

    @classmethod
    def as_dict(cls) -> dict[str, object]:
        return {
            "postgres": cls.postgres,
            "pgvector": cls.pgvector,
            "semantic_search": cls.pgvector,
            "embedding_dim": cls.embedding_dim,
            "ai_summaries": settings.ai_enabled,
        }


async def detect_capabilities() -> None:
    """Never raises — a missing extension degrades a feature, it does not fail boot."""
    if not Capabilities.postgres:
        Capabilities.pgvector = False
        return
    try:
        async with engine.connect() as conn:
            found = await conn.execute(
                text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
            )
            Capabilities.pgvector = found.first() is not None
    except Exception as exc:  # pragma: no cover - diagnostics only
        log.warning("capability detection failed: %s", exc)
        Capabilities.pgvector = False
    log.info(
        "capabilities: pgvector=%s semantic_search=%s ai_summaries=%s",
        Capabilities.pgvector,
        Capabilities.pgvector,
        settings.ai_enabled,
    )


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency — one session per request."""
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Standalone session for workers/scripts; commits on clean exit."""
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def dispose_engine() -> None:
    await engine.dispose()
