"""Ingestion (validation, dedup, batching) and the analytics engine."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.analytics import cleaning, keywords, language, sentiment, spam
from app.analytics.aggregator import build_session_analytics
from app.analytics.pipeline import process_batch
from app.analytics.topics import classify_rules, discover
from app.connectors.base.types import NormalizedMessage
from app.core.enums import (
    MessageType,
    Platform,
    ProcessingStatus,
    Sentiment,
    SessionStatus,
    SourceStatus,
    SourceType,
)
from app.messages.ingest import ingest_batch
from app.messages.normalizer import content_hash, prepare, validate
from app.models import CollectionSession, Event, Message, Source


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


@pytest.fixture
async def catalog(db):
    event = Event(event_code="BGIS_2026", name="BGIS 2026", game="BGMI")
    db.add(event)
    await db.flush()
    session = CollectionSession(
        event_id=event.id,
        session_code="BGIS_2026_GRAND_FINAL_D1",
        name="Grand Final D1",
        status=SessionStatus.LIVE,
        start_time=datetime.now(timezone.utc) - timedelta(minutes=10),
        metadata_json={"teams": ["Team Soul", "GodLike"], "players": ["Jonathan"]},
    )
    db.add(session)
    await db.flush()
    source = Source(
        session_id=session.id,
        platform=Platform.YOUTUBE,
        source_type=SourceType.LIVE_CHAT,
        external_source_id="dQw4w9WgXcQ",
        name="Main chat",
        status=SourceStatus.CONNECTED,
    )
    db.add(source)
    await db.flush()
    await db.commit()
    return {"event": event, "session": session, "source": source}


def _message(idx: int, text: str, *, author: str = "fan", minutes_ago: int = 0):
    return NormalizedMessage(
        external_message_id=f"msg-{idx}",
        message_text=text,
        timestamp=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago),
        author_id=f"UC_{author}",
        author_name=author,
        message_type=MessageType.CHAT,
        raw_payload={"id": f"msg-{idx}"},
    )


# --------------------------------------------------------------------------
# Normalisation & validation
# --------------------------------------------------------------------------


def test_validation_rejects_empty_and_idless_messages():
    assert validate(prepare(_message(1, "   "))).ok is False
    bad = _message(2, "hello")
    bad.external_message_id = ""
    assert validate(bad).ok is False


def test_validation_clamps_future_timestamps():
    message = _message(3, "hello")
    message.timestamp = datetime.now(timezone.utc) + timedelta(hours=5)
    assert validate(message).ok is True
    assert message.timestamp <= datetime.now(timezone.utc) + timedelta(seconds=5)


def test_preparation_strips_invisible_characters_but_keeps_emoji_and_slang():
    message = _message(4, "op​ clutch 🔥  bhai")
    prepare(message)
    assert message.message_text == "op clutch 🔥 bhai"


def test_content_hash_is_author_scoped():
    assert content_hash("a", "GG") == content_hash("a", "gg")
    assert content_hash("a", "GG") != content_hash("b", "GG")


# --------------------------------------------------------------------------
# Ingestion
# --------------------------------------------------------------------------


async def test_ingest_stores_messages_with_raw_payload(db, catalog):
    result = await ingest_batch(
        db,
        source=catalog["source"],
        session=catalog["session"],
        messages=[_message(1, "insane clutch"), _message(2, "gg wp")],
    )
    await db.commit()

    assert result.accepted == 2
    stored = (await db.scalars(Message.__table__.select())).all()
    assert len(stored) == 2

    row = await db.get(Message, result.inserted_ids[0])
    assert row.raw_payload is not None
    assert row.processing_status is ProcessingStatus.PENDING
    assert row.event_id == catalog["event"].id


async def test_ingest_deduplicates_within_a_batch(db, catalog):
    duplicate = _message(1, "same message")
    result = await ingest_batch(
        db,
        source=catalog["source"],
        session=catalog["session"],
        messages=[duplicate, _message(1, "same message")],
    )
    await db.commit()
    assert result.accepted == 1
    assert result.duplicates == 1


async def test_ingest_deduplicates_across_batches(db, catalog):
    first = await ingest_batch(
        db, source=catalog["source"], session=catalog["session"],
        messages=[_message(1, "hello")],
    )
    await db.commit()
    second = await ingest_batch(
        db, source=catalog["source"], session=catalog["session"],
        messages=[_message(1, "hello"), _message(2, "new one")],
    )
    await db.commit()

    assert first.accepted == 1
    assert second.accepted == 1
    assert second.duplicates == 1


async def test_ingest_rejects_invalid_messages_without_failing_the_batch(db, catalog):
    bad = _message(9, "")
    result = await ingest_batch(
        db,
        source=catalog["source"],
        session=catalog["session"],
        messages=[bad, _message(10, "valid message")],
    )
    await db.commit()
    assert result.accepted == 1
    assert result.rejected == 1


async def test_ingest_updates_source_and_session_counters(db, catalog):
    await ingest_batch(
        db,
        source=catalog["source"],
        session=catalog["session"],
        messages=[_message(i, f"message {i}") for i in range(5)],
    )
    await db.commit()

    source = await db.get(Source, catalog["source"].id)
    session = await db.get(CollectionSession, catalog["session"].id)
    assert source.messages_collected == 5
    assert session.message_count == 5
    assert source.last_message_at is not None


# --------------------------------------------------------------------------
# Language detection
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("That clutch was absolutely insane", "en"),
        ("यह बहुत बढ़िया मैच था", "hi"),
        ("bhai ye clutch bahut mast tha yaar", "hi-Latn"),
        ("இது மிகவும் நல்ல ஆட்டம்", "ta"),
        ("ఇది చాలా బాగుంది", "te"),
        ("ಇದು ತುಂಬಾ ಚೆನ್ನಾಗಿದೆ", "kn"),
        ("ഇത് വളരെ നല്ലതാണ്", "ml"),
        ("এটা খুব ভালো ছিল", "bn"),
    ],
)
def test_language_detection_covers_the_audience(text, expected):
    assert language.detect(text).language == expected


def test_emoji_only_message_is_undetermined_not_english():
    assert language.detect("🔥🔥🔥").language == "und"


def test_mixed_script_message_is_labelled_hinglish():
    assert language.detect("clutch था बहुत insane bhai").language in {"hi-Latn", "mixed"}


# --------------------------------------------------------------------------
# Sentiment
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("That clutch was insane, absolutely brilliant", Sentiment.POSITIVE),
        ("worst production ever, total garbage", Sentiment.NEGATIVE),
        ("bahut mast khela bhai zabardast", Sentiment.POSITIVE),
        ("bakwas stream, ghatiya quality", Sentiment.NEGATIVE),
        ("the match starts at 7pm", Sentiment.NEUTRAL),
        ("stream is lagging badly", Sentiment.NEGATIVE),
    ],
)
def test_sentiment_labels(text, expected):
    result = sentiment.analyse(cleaning.clean(text))
    assert result.label is expected


def test_negation_flips_polarity():
    positive = sentiment.analyse(cleaning.clean("this is good"))
    negated = sentiment.analyse(cleaning.clean("this is not good"))
    assert positive.label is Sentiment.POSITIVE
    assert negated.score < positive.score


def test_sentiment_reports_a_confidence_score():
    result = sentiment.analyse(cleaning.clean("absolutely amazing brilliant clutch"))
    assert 0.0 < result.confidence <= 1.0
    assert result.matched


def test_emoji_carries_sentiment():
    assert sentiment.analyse(cleaning.clean("🔥🔥👏")).label is Sentiment.POSITIVE
    assert sentiment.analyse(cleaning.clean("😡👎")).label is Sentiment.NEGATIVE


# --------------------------------------------------------------------------
# Spam
# --------------------------------------------------------------------------


def test_spam_detection_flags_promotional_content():
    assert spam.analyse(cleaning.clean("FREE UC giveaway click bit.ly/abc")).is_spam


def test_spam_detection_leaves_short_genuine_reactions_alone():
    for text in ("GG", "🔥🔥", "clutch!", "wp soul"):
        assert spam.analyse(cleaning.clean(text)).is_spam is False


def test_repeated_message_by_same_author_is_spam():
    cleaned = cleaning.clean("subscribe to my channel please")
    digest = content_hash("UC1", "subscribe to my channel please")
    result = spam.analyse(cleaned, author_recent_hashes={digest}, content_hash=digest)
    assert result.is_spam is True
    assert "repeated_by_author" in result.reasons


# --------------------------------------------------------------------------
# Keywords & topics
# --------------------------------------------------------------------------


def test_keyword_extraction_promotes_known_entities():
    gazetteer = keywords.Gazetteer.from_metadata(
        {"teams": ["team soul"], "players": ["jonathan"]}
    )
    result = keywords.extract(
        cleaning.clean("team soul is cracked, jonathan clutch again"), gazetteer
    )
    # Longest match wins: "soul" is also in the gazetteer but is subsumed by "team soul".
    assert result.teams == ["team soul"]
    assert result.players == ["jonathan"]
    # Entity mentions are promoted ahead of ordinary frequency keywords, in a stable order.
    assert result.keywords[:2] == ["team soul", "jonathan"]


def test_stopwords_are_not_keywords():
    result = keywords.extract(cleaning.clean("yeh hai bhai to ka ki ke"))
    assert result.keywords == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("stream is lagging and buffering badly", "TECHNICAL_ISSUES"),
        ("the casters are doing a great job on commentary", "BROADCAST_PRODUCTION"),
        ("new patch update nerfed the meta", "GAME_UPDATES"),
        ("team placement points standings", "TEAM_PERFORMANCE"),
    ],
)
def test_rule_topic_classification(text, expected):
    cleaned = cleaning.clean(text)
    assert classify_rules(cleaned.tokens, cleaned.clean).topic_key == expected


def test_topic_discovery_falls_back_to_rules_on_small_sessions():
    texts = ["stream lagging", "audio broken", "team soul winning", "gg wp"]
    topics = discover(
        message_ids=[1, 2, 3, 4],
        vectors=[],
        token_lists=[cleaning.tokenize(t) for t in texts],
        texts=texts,
        min_messages=40,
    )
    assert topics
    assert sum(t.size for t in topics) == 4


# --------------------------------------------------------------------------
# Pipeline + rollups
# --------------------------------------------------------------------------


async def test_pipeline_enriches_pending_messages(db, catalog):
    await ingest_batch(
        db,
        source=catalog["source"],
        session=catalog["session"],
        messages=[
            _message(1, "team soul clutch was insane, zabardast!"),
            _message(2, "stream is lagging badly, bakwas quality", author="critic"),
            _message(3, "FREE UC giveaway visit bit.ly/scam", author="bot"),
        ],
    )
    await db.commit()

    pending = list((await db.scalars(Message.__table__.select())).all())
    messages = list((await db.scalars(Message.__table__.select())).all())
    assert len(pending) == 3

    rows = list(
        (await db.scalars(
            __import__("sqlalchemy").select(Message).order_by(Message.id)
        )).all()
    )
    processed = await process_batch(db, rows)
    await db.commit()

    assert processed == 3
    refreshed = list(
        (await db.scalars(
            __import__("sqlalchemy").select(Message).order_by(Message.id)
        )).all()
    )
    assert all(m.processing_status is ProcessingStatus.PROCESSED for m in refreshed)
    assert refreshed[0].sentiment is Sentiment.POSITIVE
    assert refreshed[1].sentiment is Sentiment.NEGATIVE
    assert refreshed[2].is_spam is True
    assert refreshed[0].language in {"en", "hi-Latn", "mixed"}
    assert refreshed[0].keywords


async def test_session_analytics_computes_expected_aggregates(db, catalog):
    from sqlalchemy import select

    await ingest_batch(
        db,
        source=catalog["source"],
        session=catalog["session"],
        messages=[
            _message(1, "insane clutch by jonathan", author="a"),
            _message(2, "absolutely brilliant play", author="b"),
            _message(3, "worst production, terrible audio", author="c"),
            _message(4, "the match starts soon", author="a"),
        ],
    )
    await db.commit()
    rows = list((await db.scalars(select(Message))).all())
    await process_batch(db, rows)
    await db.commit()

    session = await db.get(CollectionSession, catalog["session"].id)
    analytics = await build_session_analytics(db, session)

    assert analytics.total_messages == 4
    assert analytics.unique_users == 3
    assert analytics.platform_breakdown == {"YOUTUBE": 4}
    assert sum(analytics.sentiment.values()) == 4
    assert analytics.sentiment[Sentiment.NEGATIVE.value] >= 1
    assert analytics.messages_per_minute > 0
    assert analytics.timeline
    assert analytics.top_users[0]["messages"] >= 1
    assert analytics.language_breakdown


async def test_analytics_excludes_spam_from_totals(db, catalog):
    from sqlalchemy import select

    await ingest_batch(
        db,
        source=catalog["source"],
        session=catalog["session"],
        messages=[
            _message(1, "great game everyone", author="a"),
            _message(2, "FREE UC giveaway click bit.ly/scam now", author="bot"),
        ],
    )
    await db.commit()
    rows = list((await db.scalars(select(Message))).all())
    await process_batch(db, rows)
    await db.commit()

    session = await db.get(CollectionSession, catalog["session"].id)
    analytics = await build_session_analytics(db, session)
    assert analytics.total_messages == 1
    assert analytics.spam_count == 1
