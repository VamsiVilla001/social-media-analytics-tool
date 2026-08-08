"""Search filtering and export streaming."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.analytics.pipeline import process_batch
from app.connectors.base.types import NormalizedMessage
from app.core.enums import (
    MessageType,
    Platform,
    SessionStatus,
    SourceStatus,
    SourceType,
)
from app.exports.service import analytics_to_csv, stream_messages_csv, stream_messages_json
from app.messages.ingest import ingest_batch
from app.models import CollectionSession, Event, Message, Source
from app.search.service import SearchFilters, search


@pytest.fixture
async def populated(db):
    event = Event(event_code="BGIS_2026", name="BGIS 2026", game="BGMI")
    db.add(event)
    await db.flush()
    session = CollectionSession(
        event_id=event.id,
        session_code="BGIS_2026_D1",
        name="Day 1",
        status=SessionStatus.LIVE,
        start_time=datetime.now(timezone.utc) - timedelta(minutes=30),
    )
    db.add(session)
    await db.flush()

    sources = {}
    for platform, source_type, name in (
        (Platform.YOUTUBE, SourceType.LIVE_CHAT, "YT chat"),
        (Platform.INSTAGRAM, SourceType.COMMENTS, "IG comments"),
    ):
        source = Source(
            session_id=session.id,
            platform=platform,
            source_type=source_type,
            external_source_id=f"{platform.value}-1",
            name=name,
            status=SourceStatus.CONNECTED,
        )
        db.add(source)
        await db.flush()
        sources[platform] = source

    payloads = [
        (Platform.YOUTUBE, "jonathan clutch was insane", "fan_a"),
        (Platform.YOUTUBE, "production quality is terrible today", "critic_b"),
        (Platform.YOUTUBE, "stream lagging again, fix it please", "critic_b"),
        (Platform.INSTAGRAM, "mast reel bhai zabardast", "insta_c"),
        (Platform.INSTAGRAM, "team soul deserved that win", "insta_d"),
    ]
    for index, (platform, text, author) in enumerate(payloads):
        await ingest_batch(
            db,
            source=sources[platform],
            session=session,
            messages=[
                NormalizedMessage(
                    external_message_id=f"{platform.value}-{index}",
                    message_text=text,
                    timestamp=datetime.now(timezone.utc) - timedelta(minutes=index),
                    author_id=f"UC_{author}",
                    author_name=author,
                    message_type=MessageType.CHAT,
                    raw_payload={"i": index},
                )
            ],
        )
    await db.commit()

    rows = list((await db.scalars(select(Message))).all())
    await process_batch(db, rows)
    await db.commit()
    return {"event": event, "session": session, "sources": sources}


async def test_search_without_a_query_returns_filtered_rows(db, populated):
    result = await search(
        db, SearchFilters(session_id=populated["session"].id), limit=50
    )
    assert result.total == 5
    assert result.mode == "filter"
    assert len(result.items) == 5


async def test_search_by_platform(db, populated):
    result = await search(
        db,
        SearchFilters(session_id=populated["session"].id, platform=Platform.INSTAGRAM),
    )
    assert result.total == 2
    assert {item["platform"] for item in result.items} == {"INSTAGRAM"}


async def test_search_by_author_is_a_contains_match(db, populated):
    result = await search(db, SearchFilters(author="critic"))
    assert result.total == 2
    assert all(item["author_name"] == "critic_b" for item in result.items)


async def test_search_by_sentiment(db, populated):
    from app.core.enums import Sentiment

    result = await search(db, SearchFilters(sentiment=Sentiment.NEGATIVE))
    assert result.total >= 1
    assert all(item["sentiment"] == "NEGATIVE" for item in result.items)


async def test_text_search_matches_content(db, populated):
    result = await search(db, SearchFilters(query="clutch"), mode="text")
    assert result.total == 1
    assert "clutch" in result.items[0]["message_text"]


async def test_exact_search_is_a_substring_match(db, populated):
    result = await search(db, SearchFilters(query="lagging"), mode="exact")
    assert result.total == 1


async def test_semantic_mode_reports_what_it_actually_did(db, populated, pgvector):
    """The API must never claim a semantic answer it did not give."""
    result = await search(
        db, SearchFilters(query="complaints about production"), mode="semantic"
    )
    assert result.semantic_available is pgvector
    if pgvector:
        assert result.mode == "semantic"
    else:
        # No pgvector: the request still succeeds, downgraded and honest about it.
        assert result.mode in {"text", "filter"}


async def test_embeddings_are_stored_for_processed_messages(db, populated, pgvector):
    if not pgvector:
        pytest.skip("pgvector not available in the test database")

    from sqlalchemy import text as sql_text

    stored = await db.scalar(sql_text("SELECT count(*) FROM message_embeddings"))
    assert stored == 5

    dimensions = await db.scalar(
        sql_text("SELECT vector_dims(embedding) FROM message_embeddings LIMIT 1")
    )
    assert dimensions == 384


async def test_semantic_search_returns_nearest_neighbours_in_order(
    db, populated, pgvector
):
    if not pgvector:
        pytest.skip("pgvector not available in the test database")

    result = await search(
        db, SearchFilters(query="the stream keeps buffering"), mode="semantic", limit=5
    )
    assert result.mode == "semantic"
    assert result.items

    scores = [item["score"] for item in result.items]
    assert all(score is not None for score in scores)
    # Ranked by similarity, best first.
    assert scores == sorted(scores, reverse=True)

    # The default provider is a deterministic hashing embedder — lexical rather than
    # truly semantic — so assert retrieval and ranking, not comprehension.
    assert any("lagging" in item["message_text"] for item in result.items)


async def test_semantic_search_still_honours_structured_filters(db, populated, pgvector):
    if not pgvector:
        pytest.skip("pgvector not available in the test database")

    result = await search(
        db,
        SearchFilters(query="great match", platform=Platform.INSTAGRAM),
        mode="semantic",
    )
    assert result.mode == "semantic"
    assert result.items
    assert {item["platform"] for item in result.items} == {"INSTAGRAM"}
    assert result.total == 2


async def test_semantic_search_excludes_spam_by_default(db, populated, pgvector):
    if not pgvector:
        pytest.skip("pgvector not available in the test database")

    result = await search(db, SearchFilters(query="anything at all"), mode="semantic")
    assert all(item["is_spam"] is False for item in result.items)


async def test_time_range_filter(db, populated):
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=2, seconds=30)
    result = await search(db, SearchFilters(start=cutoff))
    assert 0 < result.total < 5


async def test_search_pagination(db, populated):
    first = await search(db, SearchFilters(), limit=2, offset=0)
    second = await search(db, SearchFilters(), limit=2, offset=2)
    assert first.total == second.total == 5
    assert {i["id"] for i in first.items}.isdisjoint({i["id"] for i in second.items})


async def test_csv_export_streams_a_header_and_rows(db, populated):
    chunks = [
        chunk
        async for chunk in stream_messages_csv(
            db, SearchFilters(session_id=populated["session"].id)
        )
    ]
    body = "".join(chunks)
    assert body.startswith("id,event_id,session_id")
    assert body.count("\n") >= 6  # header + 5 rows
    assert "jonathan clutch was insane" in body


async def test_json_export_is_valid_json(db, populated):
    import json

    chunks = [
        chunk
        async for chunk in stream_messages_json(
            db, SearchFilters(session_id=populated["session"].id)
        )
    ]
    payload = json.loads("".join(chunks))
    assert payload["count"] == 5
    assert len(payload["messages"]) == 5
    assert payload["messages"][0]["platform"] in {"YOUTUBE", "INSTAGRAM"}


async def test_export_respects_max_rows(db, populated):
    import json

    chunks = [
        chunk
        async for chunk in stream_messages_json(db, SearchFilters(), max_rows=2)
    ]
    payload = json.loads("".join(chunks))
    assert payload["count"] == 2


async def test_export_respects_filters(db, populated):
    import json

    chunks = [
        chunk
        async for chunk in stream_messages_json(
            db, SearchFilters(platform=Platform.INSTAGRAM)
        )
    ]
    payload = json.loads("".join(chunks))
    assert payload["count"] == 2


def test_analytics_csv_flattens_sections():
    body = analytics_to_csv(
        {
            "total_messages": 100,
            "unique_users": 42,
            "sentiment": {"POSITIVE": 60, "NEUTRAL": 30, "NEGATIVE": 10},
            "platform_breakdown": {"YOUTUBE": 80, "INSTAGRAM": 20},
            "top_keywords": [{"term": "clutch", "count": 12}],
            "topics": [{"name": "Team Performance", "message_count": 34, "percentage": 34.7}],
            "timeline": [{"bucket": "2026-08-08T14:00:00", "total": 20}],
        }
    )
    assert "section,key,value,extra" in body
    assert "sentiment,POSITIVE,60" in body
    assert "keyword,clutch,12" in body


async def test_search_endpoint_is_reachable_and_role_gated(client, auth_headers):
    ok = await client.get("/api/messages/search?q=test", headers=auth_headers["VIEWER"])
    assert ok.status_code == 200
    assert "semantic_available" in ok.json()

    anonymous = await client.get("/api/messages/search?q=test")
    assert anonymous.status_code == 401


async def test_export_endpoint_requires_a_scope(client, auth_headers):
    response = await client.get(
        "/api/exports/messages?format=csv", headers=auth_headers["ANALYST"]
    )
    assert response.status_code == 422


async def test_export_endpoint_is_denied_to_viewers(client, auth_headers):
    response = await client.get(
        "/api/exports/messages?format=csv&session_id=whatever",
        headers=auth_headers["VIEWER"],
    )
    assert response.status_code == 403
