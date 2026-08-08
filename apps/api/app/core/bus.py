"""Cross-process realtime bus built on PostgreSQL LISTEN/NOTIFY.

The worker publishes; the API process fans out to WebSocket clients. Subscribers in the
publishing process are served directly, so a single-process development setup works
even when no listener connection can be established.

Deliberately not Redis/Kafka: one moving part fewer, and the database is already a hard
dependency.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

from app.core.config import settings

log = logging.getLogger(__name__)

CHANNEL = "tsi_events"
_MAX_NOTIFY_BYTES = 7000  # PostgreSQL caps payloads at 8000

# Topic helpers -------------------------------------------------------------
TOPIC_SYSTEM = "system:status"


def topic_messages(session_id: str) -> str:
    return f"session:{session_id}:messages"


def topic_analytics(session_id: str) -> str:
    return f"session:{session_id}:analytics"


class EventBus:
    def __init__(self) -> None:
        self._origin = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._listener: Any = None
        self._lock = asyncio.Lock()
        self._started = False

    # -- lifecycle --------------------------------------------------------
    async def start(self) -> None:
        """Attach a dedicated LISTEN connection. Failure degrades, never raises."""
        if self._started or not settings.database_url.startswith("postgresql"):
            self._started = True
            return
        self._started = True
        try:
            import asyncpg

            dsn = settings.database_url.replace("+asyncpg", "")
            self._listener = await asyncpg.connect(dsn)
            await self._listener.add_listener(CHANNEL, self._on_notify)
            log.info("realtime bus listening on %s", CHANNEL)
        except Exception as exc:
            self._listener = None
            log.warning(
                "realtime bus running in-process only (LISTEN unavailable: %s)", exc
            )

    async def stop(self) -> None:
        if self._listener is not None:
            try:
                await self._listener.remove_listener(CHANNEL, self._on_notify)
                await self._listener.close()
            except Exception:  # pragma: no cover - shutdown best effort
                pass
            self._listener = None
        self._started = False

    # -- publish ----------------------------------------------------------
    async def publish(self, topic: str, payload: dict[str, Any]) -> None:
        envelope = {"topic": topic, "origin": self._origin, "data": payload}
        self._dispatch_local(topic, payload)
        await self._notify(envelope)

    async def _notify(self, envelope: dict[str, Any]) -> None:
        if not settings.database_url.startswith("postgresql"):
            return
        body = json.dumps(envelope, default=str, separators=(",", ":"))
        if len(body.encode()) > _MAX_NOTIFY_BYTES:
            # Too large to broadcast verbatim — send a signal so peers refetch.
            envelope = {
                "topic": envelope["topic"],
                "origin": envelope["origin"],
                "data": {"truncated": True},
            }
            body = json.dumps(envelope, separators=(",", ":"))
        try:
            from sqlalchemy import text

            from app.core.db import engine

            async with engine.connect() as conn:
                await conn.execute(
                    text("SELECT pg_notify(:chan, :body)"),
                    {"chan": CHANNEL, "body": body},
                )
                await conn.commit()
        except Exception as exc:  # pragma: no cover - realtime is best effort
            log.debug("notify failed for %s: %s", envelope["topic"], exc)

    def _on_notify(self, _conn: Any, _pid: int, _channel: str, body: str) -> None:
        try:
            envelope = json.loads(body)
        except json.JSONDecodeError:
            return
        if envelope.get("origin") == self._origin:
            return  # already delivered locally
        self._dispatch_local(envelope.get("topic", ""), envelope.get("data", {}))

    def _dispatch_local(self, topic: str, data: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(topic, ())):
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:
                # Slow consumer: drop the oldest frame rather than stalling ingestion.
                try:
                    queue.get_nowait()
                    queue.put_nowait(data)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass

    # -- subscribe --------------------------------------------------------
    async def subscribe(
        self, topics: list[str], *, maxsize: int = 500
    ) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=maxsize)
        async with self._lock:
            for topic in topics:
                self._subscribers.setdefault(topic, set()).add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            async with self._lock:
                for topic in topics:
                    holders = self._subscribers.get(topic)
                    if holders:
                        holders.discard(queue)
                        if not holders:
                            self._subscribers.pop(topic, None)

    @property
    def subscriber_count(self) -> int:
        return sum(len(v) for v in self._subscribers.values())


bus = EventBus()
