"""Collector supervisor.

Owns runtime behaviour for every source that has ``is_collecting = True``. Leases are
claimed with ``FOR UPDATE SKIP LOCKED`` so multiple workers can run safely.

Failure containment is the whole point of this module: one source dying must never
affect its siblings, its session, or the loop itself.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.connections import service as connection_service
from app.connectors import registry
from app.connectors.base.errors import ConnectorError, TransientError
from app.connectors.base.types import SourceContext
from app.core.config import settings
from app.core.db import session_scope
from app.core.enums import SessionStatus, SourceStatus
from app.messages.ingest import ingest_batch, publish_live
from app.models import CollectionSession, PlatformConnection, Source

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class CollectorSupervisor:
    def __init__(self) -> None:
        self.worker_id = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._running = False
        self._inflight: set[str] = set()
        self._semaphore = asyncio.Semaphore(settings.collector_max_concurrent_sources)

    async def run(self, stop_event: asyncio.Event) -> None:
        self._running = True
        log.info("collector supervisor started (worker=%s)", self.worker_id)
        while not stop_event.is_set():
            try:
                claimed = await self._claim_due_sources()
                for source_id in claimed:
                    asyncio.create_task(self._service_source(source_id))
            except Exception:
                log.exception("collector tick failed")
            try:
                await asyncio.wait_for(
                    stop_event.wait(), timeout=settings.collector_tick_seconds
                )
            except asyncio.TimeoutError:
                continue
        self._running = False
        log.info("collector supervisor stopped")

    # -- claiming ---------------------------------------------------------
    async def _claim_due_sources(self) -> list[str]:
        free_slots = settings.collector_max_concurrent_sources - len(self._inflight)
        if free_slots <= 0:
            return []

        now = _now()
        lease_until = now + timedelta(seconds=settings.collector_lease_seconds)

        async with session_scope() as db:
            candidates = (
                await db.execute(
                    select(Source.id)
                    .where(
                        Source.is_collecting.is_(True),
                        or_(Source.next_poll_at.is_(None), Source.next_poll_at <= now),
                        or_(
                            Source.lease_owner.is_(None),
                            Source.lease_expires_at.is_(None),
                            Source.lease_expires_at <= now,
                        ),
                    )
                    .order_by(Source.next_poll_at.asc().nullsfirst())
                    .limit(free_slots)
                    .with_for_update(skip_locked=True)
                )
            ).all()

            claimed: list[str] = []
            for (source_id,) in candidates:
                if source_id in self._inflight:
                    continue
                await db.execute(
                    update(Source)
                    .where(Source.id == source_id)
                    .values(lease_owner=self.worker_id, lease_expires_at=lease_until)
                )
                claimed.append(source_id)
                self._inflight.add(source_id)
            return claimed

    # -- servicing --------------------------------------------------------
    async def _service_source(self, source_id: str) -> None:
        async with self._semaphore:
            try:
                await self._poll_once(source_id)
            except Exception:
                # Absolutely nothing escapes: a bug here would stall the whole worker.
                log.exception("unhandled error servicing source %s", source_id)
            finally:
                self._inflight.discard(source_id)

    async def _poll_once(self, source_id: str) -> None:
        async with session_scope() as db:
            source = await db.get(Source, source_id)
            if source is None or not source.is_collecting:
                return
            session = await db.get(CollectionSession, source.session_id)
            if session is None or session.status == SessionStatus.ARCHIVED:
                source.is_collecting = False
                source.status = SourceStatus.DISCONNECTED
                return

            secret, credential_config = await self._credential(db, source)
            context = SourceContext(
                source_id=source.id,
                session_id=source.session_id,
                event_id=session.event_id,
                platform=source.platform,
                source_type=source.source_type,
                external_source_id=source.external_source_id,
                name=source.name,
                url=source.url,
                configuration=dict(source.configuration or {}),
                cursor=dict(source.cursor or {}),
                credential=secret,
                credential_config=credential_config,
            )

            connector = None
            try:
                connector = registry.build_connector(context)
                await connector.start_collection()
                result = await connector.fetch_messages()
            except ConnectorError as exc:
                await self._handle_failure(db, source, session, exc)
                return
            except Exception as exc:
                await self._handle_failure(
                    db, source, session, TransientError(f"unexpected: {exc}")
                )
                return
            finally:
                if connector is not None:
                    try:
                        await connector.disconnect()
                    except Exception:  # pragma: no cover
                        log.debug("disconnect failed for source %s", source_id)

            ingest = await ingest_batch(
                db, source=source, session=session, messages=result.messages
            )

            source.cursor = result.cursor or source.cursor
            source.status = SourceStatus.CONNECTED
            source.consecutive_errors = 0
            source.last_error = None
            source.last_polled_at = _now()
            source.lease_owner = None
            source.lease_expires_at = None

            if result.exhausted:
                source.is_collecting = False
                source.status = SourceStatus.COMPLETED
                source.next_poll_at = None
                log.info(
                    "source %s completed (%s)", source.name, result.note or "exhausted"
                )
                await self._maybe_complete_session(db, session)
            else:
                delay = max(1.0, float(result.next_poll_in or 5.0))
                # Small jitter so many sources do not stampede the same second.
                delay *= random.uniform(0.95, 1.15)
                source.next_poll_at = _now() + timedelta(seconds=delay)

            if ingest.accepted:
                log.debug(
                    "source=%s ingested=%d duplicates=%d rejected=%d",
                    source.name,
                    ingest.accepted,
                    ingest.duplicates,
                    ingest.rejected,
                )

        # Published outside the DB transaction so realtime never holds a lock.
        if ingest.accepted:
            await publish_live(
                session_id=session.id,
                source=source,
                messages=result.messages,
                accepted_ids=ingest.inserted_ids,
            )

    async def _credential(
        self, db: AsyncSession, source: Source
    ) -> tuple[str | None, dict]:
        """Resolve the source's credential, renewing an expiring OAuth token first."""
        if not source.connection_id:
            return None, {}
        connection = await db.get(PlatformConnection, source.connection_id)
        return await connection_service.resolve_credential(db, connection)

    async def _handle_failure(
        self,
        db: AsyncSession,
        source: Source,
        session: CollectionSession,
        error: ConnectorError,
    ) -> None:
        source.consecutive_errors += 1
        source.status = error.status
        source.last_error = error.message[:1000]
        source.last_error_at = _now()
        source.last_polled_at = _now()
        source.lease_owner = None
        source.lease_expires_at = None

        if not error.retryable:
            source.is_collecting = False
            source.next_poll_at = None
            log.warning(
                "source %s halted (%s): %s", source.name, error.status.value, error.message
            )
            await self._maybe_complete_session(db, session)
            return

        backoff = error.retry_after or min(
            settings.collector_max_backoff_seconds,
            (2 ** min(source.consecutive_errors, 8)) * random.uniform(0.8, 1.4),
        )
        source.next_poll_at = _now() + timedelta(seconds=backoff)
        log.warning(
            "source %s failed (%s), retrying in %.0fs: %s",
            source.name,
            error.status.value,
            backoff,
            error.message,
        )

    async def _maybe_complete_session(
        self, db: AsyncSession, session: CollectionSession
    ) -> None:
        """A session leaves LIVE only when no source is still collecting."""
        if session.status != SessionStatus.LIVE:
            return
        # Autoflush is off on these sessions, so the caller's `is_collecting = False`
        # is still pending. Without this flush the query below reads the old row and
        # the session would stay LIVE forever after its last source finished.
        await db.flush()
        still_active = await db.scalar(
            select(Source.id).where(
                Source.session_id == session.id, Source.is_collecting.is_(True)
            )
        )
        if still_active is None:
            session.status = SessionStatus.COMPLETED
            session.end_time = session.end_time or _now()
            log.info("session %s completed — no sources remain active", session.session_code)


async def release_stale_leases() -> int:
    """Recover work abandoned by a crashed worker."""
    async with session_scope() as db:
        result = await db.execute(
            update(Source)
            .where(
                Source.lease_owner.is_not(None),
                Source.lease_expires_at < _now(),
            )
            .values(lease_owner=None, lease_expires_at=None)
            .returning(Source.id)
        )
        released = result.all()
    if released:
        log.info("released %d stale collector lease(s)", len(released))
    return len(released)
