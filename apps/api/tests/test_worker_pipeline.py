"""End-to-end worker pipeline.

Drives the real collector supervisor, processing loop and scheduler against a stubbed
connector, so the seams between collection, enrichment and analytics are covered rather
than each half being tested in isolation.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.connectors.base.connector import SocialConnector
from app.connectors.base.errors import AuthError, RateLimitError
from app.connectors.base.types import FetchResult, HealthReport, NormalizedMessage
from app.core.enums import (
    MessageType,
    Platform,
    ProcessingStatus,
    SessionStatus,
    SourceStatus,
    SourceType,
)
from app.models import AnalyticsSnapshot, CollectionSession, Event, Message, Source


class StubConnector(SocialConnector):
    """A connector whose behaviour each test scripts up front."""

    platform = Platform.YOUTUBE
    supported_types = {SourceType.LIVE_CHAT}

    batches: list[list[tuple[str, str, str]]] = []
    error: Exception | None = None
    exhaust_after: int | None = None
    calls = 0

    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def fetch_messages(self) -> FetchResult:
        type(self).calls += 1
        if type(self).error is not None:
            raise type(self).error

        batch = type(self).batches.pop(0) if type(self).batches else []
        messages = [
            NormalizedMessage(
                external_message_id=external_id,
                message_text=text,
                timestamp=datetime.now(timezone.utc),
                author_id=f"UC_{author}",
                author_name=author,
                message_type=MessageType.CHAT,
                raw_payload={"id": external_id},
            )
            for external_id, text, author in batch
        ]
        exhausted = (
            type(self).exhaust_after is not None
            and type(self).calls >= type(self).exhaust_after
        )
        return FetchResult(
            messages=messages,
            cursor={"page_token": f"page-{type(self).calls}"},
            next_poll_in=3.0,
            exhausted=exhausted,
        )

    def normalize_message(self, raw: dict) -> NormalizedMessage | None:  # pragma: no cover
        return None

    async def health_check(self) -> HealthReport:
        return HealthReport(True, "stub", datetime.now(timezone.utc))


@pytest.fixture(autouse=True)
def reset_stub():
    StubConnector.batches = []
    StubConnector.error = None
    StubConnector.exhaust_after = None
    StubConnector.calls = 0
    yield


@pytest.fixture
async def wired(db, session_factory, monkeypatch):
    """Point the worker's session factory and the registry at the test fixtures."""
    import app.core.db as core_db
    from app.connectors import registry

    monkeypatch.setattr(core_db, "SessionLocal", session_factory)
    monkeypatch.setattr(
        registry, "build_connector", lambda context: StubConnector(context)
    )
    monkeypatch.setattr(registry, "is_supported", lambda platform, source_type: True)

    event = Event(event_code="BGIS_2026", name="BGIS 2026", game="BGMI")
    db.add(event)
    await db.flush()
    session = CollectionSession(
        event_id=event.id,
        session_code="BGIS_2026_D1",
        name="Day 1",
        status=SessionStatus.LIVE,
        start_time=datetime.now(timezone.utc) - timedelta(minutes=5),
        metadata_json={"teams": ["Team Soul"], "players": ["Jonathan"]},
    )
    db.add(session)
    await db.flush()
    source = Source(
        session_id=session.id,
        platform=Platform.YOUTUBE,
        source_type=SourceType.LIVE_CHAT,
        external_source_id="dQw4w9WgXcQ",
        name="Main chat",
        status=SourceStatus.CONNECTING,
        is_collecting=True,
        next_poll_at=datetime.now(timezone.utc),
    )
    db.add(source)
    await db.flush()
    await db.commit()
    return {"event": event, "session": session, "source": source}


async def test_collector_ingests_and_checkpoints(db, wired):
    from app.worker.collector import CollectorSupervisor

    StubConnector.batches = [
        [
            ("m1", "team soul clutch was insane", "fan_a"),
            ("m2", "stream is lagging badly", "critic_b"),
        ]
    ]

    supervisor = CollectorSupervisor()
    await supervisor._poll_once(wired["source"].id)

    source = await db.get(Source, wired["source"].id)
    await db.refresh(source)
    assert source.status is SourceStatus.CONNECTED
    assert source.messages_collected == 2
    assert source.cursor["page_token"] == "page-1"
    assert source.next_poll_at is not None
    assert source.lease_owner is None

    stored = list((await db.scalars(select(Message))).all())
    assert len(stored) == 2
    assert {m.processing_status for m in stored} == {ProcessingStatus.PENDING}
    assert all(m.raw_payload for m in stored)


async def test_collector_does_not_reingest_the_same_message(db, wired):
    from app.worker.collector import CollectorSupervisor

    StubConnector.batches = [
        [("m1", "gg", "fan")],
        [("m1", "gg", "fan"), ("m2", "wp", "fan")],
    ]
    supervisor = CollectorSupervisor()
    await supervisor._poll_once(wired["source"].id)
    await supervisor._poll_once(wired["source"].id)

    stored = list((await db.scalars(select(Message))).all())
    assert len(stored) == 2

    source = await db.get(Source, wired["source"].id)
    await db.refresh(source)
    assert source.messages_collected == 2


async def test_retryable_failure_backs_off_and_keeps_collecting(db, wired):
    from app.worker.collector import CollectorSupervisor

    StubConnector.error = RateLimitError("quotaExceeded")
    supervisor = CollectorSupervisor()
    await supervisor._poll_once(wired["source"].id)

    source = await db.get(Source, wired["source"].id)
    await db.refresh(source)
    assert source.status is SourceStatus.RATE_LIMITED
    assert source.is_collecting is True          # still scheduled
    assert source.consecutive_errors == 1
    # SQLite returns naive datetimes; compare on a common footing.
    next_poll = source.next_poll_at
    if next_poll.tzinfo is None:
        next_poll = next_poll.replace(tzinfo=timezone.utc)
    assert next_poll > datetime.now(timezone.utc)
    assert "quota" in (source.last_error or "").lower()


async def test_fatal_failure_parks_the_source_without_touching_others(
    db, wired, session_factory
):
    from app.worker.collector import CollectorSupervisor

    sibling = Source(
        session_id=wired["session"].id,
        platform=Platform.INSTAGRAM,
        source_type=SourceType.COMMENTS,
        external_source_id="17895695668004550",
        name="IG comments",
        status=SourceStatus.CONNECTED,
        is_collecting=True,
    )
    db.add(sibling)
    await db.commit()

    StubConnector.error = AuthError("invalid api key")
    supervisor = CollectorSupervisor()
    await supervisor._poll_once(wired["source"].id)

    failed = await db.get(Source, wired["source"].id)
    await db.refresh(failed)
    assert failed.status is SourceStatus.AUTH_REQUIRED
    assert failed.is_collecting is False
    assert failed.next_poll_at is None

    # The sibling is untouched and the session stays live because it is still collecting.
    survivor = await db.get(Source, sibling.id)
    await db.refresh(survivor)
    assert survivor.is_collecting is True
    assert survivor.status is SourceStatus.CONNECTED

    session = await db.get(CollectionSession, wired["session"].id)
    await db.refresh(session)
    assert session.status is SessionStatus.LIVE


async def test_session_completes_when_the_last_source_finishes(db, wired):
    from app.worker.collector import CollectorSupervisor

    StubConnector.batches = [[("m1", "final message", "fan")]]
    StubConnector.exhaust_after = 1

    supervisor = CollectorSupervisor()
    await supervisor._poll_once(wired["source"].id)

    source = await db.get(Source, wired["source"].id)
    await db.refresh(source)
    assert source.status is SourceStatus.COMPLETED
    assert source.is_collecting is False

    session = await db.get(CollectionSession, wired["session"].id)
    await db.refresh(session)
    assert session.status is SessionStatus.COMPLETED
    assert session.end_time is not None


async def test_full_pipeline_collect_process_snapshot(db, wired, session_factory):
    from app.worker import processor, scheduler
    from app.worker.collector import CollectorSupervisor

    StubConnector.batches = [
        [
            ("m1", "team soul clutch was insane bhai zabardast", "fan_a"),
            ("m2", "stream lagging badly, bakwas quality", "critic_b"),
            ("m3", "FREE UC giveaway visit bit.ly/scam now", "bot_c"),
            ("m4", "casters are doing a great job today", "fan_d"),
        ]
    ]

    # 1. Collect.
    await CollectorSupervisor()._poll_once(wired["source"].id)
    assert len(list((await db.scalars(select(Message))).all())) == 4

    # 2. Enrich — the loop claims PENDING rows and writes them back PROCESSED.
    processed = await processor.process_once()
    assert processed == 4

    messages = list(
        (await db.scalars(select(Message).order_by(Message.id))).all()
    )
    for message in messages:
        await db.refresh(message)
    assert all(m.processing_status is ProcessingStatus.PROCESSED for m in messages)
    assert messages[0].sentiment is not None
    assert messages[0].language is not None
    assert messages[2].is_spam is True

    # 3. Roll up.
    await scheduler.snapshot_active_sessions()

    snapshot = await db.scalar(
        select(AnalyticsSnapshot)
        .where(AnalyticsSnapshot.session_id == wired["session"].id)
        .order_by(AnalyticsSnapshot.timestamp.desc())
        .limit(1)
    )
    assert snapshot is not None
    assert snapshot.total_messages == 3          # spam excluded
    assert snapshot.unique_users == 3
    assert snapshot.platform_breakdown == {"YOUTUBE": 3}
    assert snapshot.spam_count == 1
    assert snapshot.payload["timeline"]


async def test_stuck_messages_are_requeued(db, wired, session_factory):
    from app.worker import processor

    db.add(
        Message(
            event_id=wired["event"].id,
            session_id=wired["session"].id,
            source_id=wired["source"].id,
            platform=Platform.YOUTUBE,
            external_message_id="stuck-1",
            message_text="abandoned mid-processing",
            timestamp=datetime.now(timezone.utc),
            received_at=datetime.now(timezone.utc) - timedelta(minutes=45),
            processing_status=ProcessingStatus.PROCESSING,
        )
    )
    await db.commit()

    requeued = await processor.requeue_stuck_messages(older_than_minutes=10)
    assert requeued == 1

    message = await db.scalar(
        select(Message).where(Message.external_message_id == "stuck-1")
    )
    await db.refresh(message)
    assert message.processing_status is ProcessingStatus.PENDING


async def test_stale_leases_are_released(db, wired, session_factory):
    from app.worker.collector import release_stale_leases

    source = await db.get(Source, wired["source"].id)
    source.lease_owner = "dead-worker"
    source.lease_expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db.commit()

    assert await release_stale_leases() == 1

    await db.refresh(source)
    assert source.lease_owner is None
