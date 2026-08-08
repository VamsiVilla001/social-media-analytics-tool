"""WebSocket endpoints for the live monitor.

    /ws/sessions/{session_id}/messages   live normalised message feed
    /ws/sessions/{session_id}/analytics  periodic analytics/health pushes
    /ws/system/status                    global collector + processing health

Clients never poll. The worker publishes to the bus; this process fans out.
Authentication uses the access token as a query parameter because browsers cannot set
headers on a WebSocket handshake.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import func, select

from app.core.bus import TOPIC_SYSTEM, bus, topic_analytics, topic_messages
from app.core.db import SessionLocal
from app.core.enums import ROLE_RANK, Role, SessionStatus, SourceStatus
from app.core.security import JWTError, decode_token
from app.models import CollectionSession, Message, Source, User

log = logging.getLogger(__name__)
router = APIRouter()

HEARTBEAT_SECONDS = 20.0
CLOSE_UNAUTHORISED = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_NOT_FOUND = 4404


async def _authenticate(websocket: WebSocket, token: str | None) -> User | None:
    if not token:
        await websocket.close(code=CLOSE_UNAUTHORISED, reason="Authentication required")
        return None
    try:
        payload = decode_token(token, expected_type="access")
    except JWTError:
        await websocket.close(code=CLOSE_UNAUTHORISED, reason="Invalid or expired token")
        return None

    async with SessionLocal() as db:
        user = await db.scalar(select(User).where(User.id == payload.get("sub")))
    if user is None or not user.is_active:
        await websocket.close(code=CLOSE_FORBIDDEN, reason="Account unavailable")
        return None
    if ROLE_RANK.get(user.role, 0) < ROLE_RANK[Role.VIEWER]:
        await websocket.close(code=CLOSE_FORBIDDEN, reason="Insufficient role")
        return None
    return user


async def _resolve_session(websocket: WebSocket, session_id: str) -> str | None:
    async with SessionLocal() as db:
        session = await db.scalar(
            select(CollectionSession).where(
                (CollectionSession.id == session_id)
                | (CollectionSession.session_code == session_id)
            )
        )
    if session is None:
        await websocket.close(code=CLOSE_NOT_FOUND, reason="Session not found")
        return None
    return session.id


async def _pump(websocket: WebSocket, topics: list[str]) -> None:
    """Forward bus events to the socket, with a heartbeat so proxies stay open."""
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1000)

    async def reader() -> None:
        async for event in bus.subscribe(topics):
            await queue.put(event)

    async def client_watch() -> None:
        # Detect disconnects promptly; the client may also send filter updates.
        while True:
            await websocket.receive_text()

    reader_task = asyncio.create_task(reader())
    watch_task = asyncio.create_task(client_watch())
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "heartbeat"})
                continue
            await websocket.send_json(event)
            if watch_task.done():
                break
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for task in (reader_task, watch_task):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task


@router.websocket("/ws/sessions/{session_id}/messages")
async def session_messages(
    websocket: WebSocket,
    session_id: str,
    token: str | None = Query(default=None),
) -> None:
    await websocket.accept()
    if await _authenticate(websocket, token) is None:
        return
    resolved = await _resolve_session(websocket, session_id)
    if resolved is None:
        return

    await websocket.send_json(
        {"type": "connected", "channel": "messages", "session_id": resolved}
    )
    await _pump(websocket, [topic_messages(resolved)])


@router.websocket("/ws/sessions/{session_id}/analytics")
async def session_analytics(
    websocket: WebSocket,
    session_id: str,
    token: str | None = Query(default=None),
) -> None:
    await websocket.accept()
    if await _authenticate(websocket, token) is None:
        return
    resolved = await _resolve_session(websocket, session_id)
    if resolved is None:
        return

    await websocket.send_json(
        {"type": "connected", "channel": "analytics", "session_id": resolved}
    )
    await _pump(websocket, [topic_analytics(resolved)])


@router.websocket("/ws/system/status")
async def system_status(
    websocket: WebSocket, token: str | None = Query(default=None)
) -> None:
    await websocket.accept()
    if await _authenticate(websocket, token) is None:
        return

    await websocket.send_json({"type": "connected", "channel": "system"})
    await websocket.send_json(await collect_system_status())
    await _pump(websocket, [TOPIC_SYSTEM])


async def collect_system_status() -> dict[str, Any]:
    """Snapshot used for the initial frame and by the worker's periodic broadcast."""
    from app.core.enums import ProcessingStatus

    async with SessionLocal() as db:
        live_sessions = int(
            await db.scalar(
                select(func.count(CollectionSession.id)).where(
                    CollectionSession.status == SessionStatus.LIVE
                )
            )
            or 0
        )
        collecting = int(
            await db.scalar(
                select(func.count(Source.id)).where(Source.is_collecting.is_(True))
            )
            or 0
        )
        by_status = (
            await db.execute(
                select(Source.status, func.count(Source.id)).group_by(Source.status)
            )
        ).all()
        pending = int(
            await db.scalar(
                select(func.count(Message.id)).where(
                    Message.processing_status == ProcessingStatus.PENDING
                )
            )
            or 0
        )
        failed = int(
            await db.scalar(
                select(func.count(Message.id)).where(
                    Message.processing_status == ProcessingStatus.FAILED
                )
            )
            or 0
        )

    counts = {
        (status.value if hasattr(status, "value") else str(status)): int(count)
        for status, count in by_status
    }
    return {
        "type": "system_status",
        "live_sessions": live_sessions,
        "collecting_sources": collecting,
        "sources_by_status": counts,
        "sources_in_error": counts.get(SourceStatus.ERROR.value, 0)
        + counts.get(SourceStatus.AUTH_REQUIRED.value, 0),
        "processing_backlog": pending,
        "processing_failed": failed,
    }
