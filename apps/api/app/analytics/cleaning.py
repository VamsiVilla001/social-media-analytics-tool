"""Text cleaning for analysis. Never mutates the stored original."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_MENTION = re.compile(r"@([A-Za-z0-9_.]{2,40})")
_HASHTAG = re.compile(r"#([\wऀ-ൿ]{2,60})", re.UNICODE)
_YT_EMOTE = re.compile(r":[a-zA-Z0-9_+-]{2,40}:")
_REPEATED_CHARS = re.compile(r"(.)\1{2,}", re.UNICODE)
_REPEATED_WORDS = re.compile(r"\b(\w+)( \1\b)+", re.IGNORECASE | re.UNICODE)
_PUNCT_RUN = re.compile(r"([!?.,])\1{2,}")
_NUMBERS = re.compile(r"\b\d{1,4}\b")
_WS = re.compile(r"\s+")

_EMOJI_RANGES = (
    (0x1F300, 0x1FAFF),
    (0x2600, 0x27BF),
    (0x1F000, 0x1F0FF),
    (0xFE00, 0xFE0F),
    (0x1F1E6, 0x1F1FF),
    (0x2190, 0x21FF),
    (0x2B00, 0x2BFF),
)


def is_emoji(char: str) -> bool:
    code = ord(char)
    return any(low <= code <= high for low, high in _EMOJI_RANGES)


@dataclass(slots=True)
class CleanedText:
    original: str
    clean: str
    tokens: list[str]
    emojis: list[str] = field(default_factory=list)
    hashtags: list[str] = field(default_factory=list)
    mentions: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)
    emotes: list[str] = field(default_factory=list)
    has_repetition: bool = False
    letter_ratio: float = 0.0
    uppercase_ratio: float = 0.0


def clean(text: str) -> CleanedText:
    original = text or ""
    working = unicodedata.normalize("NFKC", original)

    urls = _URL.findall(working)
    working = _URL.sub(" ", working)

    emotes = _YT_EMOTE.findall(working)
    working = _YT_EMOTE.sub(" ", working)

    hashtags = [h.lower() for h in _HASHTAG.findall(working)]
    mentions = [m.lower() for m in _MENTION.findall(working)]
    working = _HASHTAG.sub(lambda m: f" {m.group(1)} ", working)
    working = _MENTION.sub(" ", working)

    emojis = [c for c in working if is_emoji(c)]
    working = "".join(" " if is_emoji(c) else c for c in working)

    had_repeat = bool(_REPEATED_CHARS.search(working)) or bool(
        _REPEATED_WORDS.search(working)
    )
    # "GOOOOOAL" → "GOOAL": keeps the emphasis signal, normalises the token.
    working = _REPEATED_CHARS.sub(r"\1\1", working)
    working = _REPEATED_WORDS.sub(r"\1", working)
    working = _PUNCT_RUN.sub(r"\1", working)

    letters = sum(1 for c in working if c.isalpha())
    uppers = sum(1 for c in working if c.isupper())
    total = max(1, len(working.strip()))

    normalised = _WS.sub(" ", working).strip()
    tokens = tokenize(normalised)

    return CleanedText(
        original=original,
        clean=normalised,
        tokens=tokens,
        emojis=emojis,
        hashtags=hashtags,
        mentions=mentions,
        urls=urls,
        emotes=emotes,
        has_repetition=had_repeat,
        letter_ratio=letters / total,
        uppercase_ratio=(uppers / letters) if letters else 0.0,
    )


def tokenize(text: str) -> list[str]:
    """Unicode-aware word split that keeps Indic scripts and in-word apostrophes."""
    out: list[str] = []
    buffer: list[str] = []
    for char in text:
        if char.isalnum() or char in "'_":
            buffer.append(char)
        else:
            if buffer:
                out.append("".join(buffer).lower())
                buffer = []
    if buffer:
        out.append("".join(buffer).lower())
    return [t for t in out if t]


def strip_numbers(tokens: list[str]) -> list[str]:
    return [t for t in tokens if not _NUMBERS.fullmatch(t)]
