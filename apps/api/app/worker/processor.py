"""Message processing loop.

Pulls PENDING messages off the queue in batches and enriches them. Completely
decoupled from collection: if this loop stops, ingestion continues and the backlog
drains once it restarts.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select, update

from app.analytics.pipeline import process_batch
from app.core.config import settings
from app.core.db import session_scope
from app.core.enums import ProcessingStatus
from app.models import Message

log = logging.getLogger(__name__)


async def process_once(batch_size: int | None = None) -> int:
    """Claim and enrich one batch. Returns the number of messages processed."""
    size = batch_size or settings.processing_batch_size

    async with session_scope() as db:
        claimed = (
            await db.execute(
                select(Message.id)
                .where(Message.processing_status == ProcessingStatus.PENDING)
                .order_by(Message.id)
                .limit(size)
                .with_for_update(skip_locked=True)
            )
        ).all()
        ids = [row[0] for row in claimed]
        if not ids:
            return 0
        await db.execute(
            update(Message)
            .where(Message.id.in_(ids))
            .values(processing_status=ProcessingStatus.PROCESSING)
        )

    async with session_scope() as db:
        messages = list(
            (await db.scalars(select(Message).where(Message.id.in_(ids)))).all()
        )
        processed = await process_batch(db, messages)

    if processed:
        log.debug("processed %d message(s)", processed)
    return processed


async def run(stop_event: asyncio.Event) -> None:
    log.info("processing loop started")
    while not stop_event.is_set():
        try:
            processed = await process_once()
        except Exception:
            log.exception("processing batch failed")
            processed = 0

        if processed:
            # Drain aggressively while there is a backlog.
            continue
        try:
            await asyncio.wait_for(
                stop_event.wait(), timeout=settings.processing_interval_seconds
            )
        except asyncio.TimeoutError:
            continue
    log.info("processing loop stopped")


async def requeue_stuck_messages(older_than_minutes: int = 10) -> int:
    """Return messages abandoned mid-processing (worker crash) to the queue."""
    from datetime import datetime, timedelta, timezone

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=older_than_minutes)
    async with session_scope() as db:
        result = await db.execute(
            update(Message)
            .where(
                Message.processing_status == ProcessingStatus.PROCESSING,
                Message.received_at < cutoff,
            )
            .values(processing_status=ProcessingStatus.PENDING)
            .returning(Message.id)
        )
        rows = result.all()
    if rows:
        log.info("requeued %d stuck message(s)", len(rows))
    return len(rows)
