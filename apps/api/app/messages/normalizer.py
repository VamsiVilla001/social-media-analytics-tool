"""Validation and canonicalisation applied to every message before it is stored.

Runs *after* the connector's platform-specific `normalize_message` and *before* the
database. Nothing here knows about YouTube or Instagram.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.connectors.base.types import NormalizedMessage

MAX_TEXT_CHARS = 8000
MAX_NAME_CHARS = 255
MAX_URL_CHARS = 600
MAX_ID_CHARS = 255

# Zero-width and bidi control characters used to slip past filters.
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE = re.compile(r"\s+")


@dataclass(slots=True)
class ValidationOutcome:
    ok: bool
    reason: str | None = None


def _clip(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value[:limit] if value else None


def canonical_text(text: str) -> str:
    """NFKC + control-character stripping. Keeps emoji, casing and slang intact —
    esports vocabulary must not be 'corrected'."""
    normalised = unicodedata.normalize("NFKC", text)
    normalised = _INVISIBLE.sub("", normalised)
    normalised = _CONTROL.sub(" ", normalised)
    return _WHITESPACE.sub(" ", normalised).strip()


def content_hash(author_id: str | None, text: str) -> str:
    """Identifies repeated content by the same author (flood/copypasta detection)."""
    digest = hashlib.sha1(
        f"{author_id or ''}\x1f{text.casefold()}".encode("utf-8", "ignore")
    ).hexdigest()
    return digest[:40]


def validate(message: NormalizedMessage) -> ValidationOutcome:
    if not message.external_message_id:
        return ValidationOutcome(False, "missing external id")
    if len(message.external_message_id) > MAX_ID_CHARS:
        return ValidationOutcome(False, "external id too long")
    if not message.is_deleted and not (message.message_text or "").strip():
        return ValidationOutcome(False, "empty message")

    now = datetime.now(timezone.utc)
    stamp = message.timestamp
    if stamp.tzinfo is None:
        message.timestamp = stamp.replace(tzinfo=timezone.utc)
    if message.timestamp > now + timedelta(minutes=10):
        # Clock skew from the platform; clamp rather than discard.
        message.timestamp = now
    if message.timestamp < now - timedelta(days=3650):
        return ValidationOutcome(False, "timestamp implausibly old")
    return ValidationOutcome(True)


def prepare(message: NormalizedMessage) -> NormalizedMessage:
    """Idempotent clean-up applied in place; returns the same object for chaining."""
    text = canonical_text(message.message_text or "")
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS]
    message.message_text = text
    message.author_id = _clip(message.author_id, MAX_ID_CHARS)
    message.author_name = _clip(message.author_name, MAX_NAME_CHARS)
    message.author_profile_url = _clip(message.author_profile_url, MAX_URL_CHARS)
    message.parent_external_id = _clip(message.parent_external_id, MAX_ID_CHARS)
    return message
