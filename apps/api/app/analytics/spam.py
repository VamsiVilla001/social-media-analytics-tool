"""Spam and near-duplicate detection.

Chat spam in esports broadcasts is mostly: emoji walls, copypasta, giveaway bait,
link drops and single-user floods. This scores those without punishing legitimate
short reactions ("GG", "🔥🔥") — those are the product, not noise.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.analytics.cleaning import CleanedText

_PROMO_PATTERNS = [
    re.compile(r"\b(free\s*(uc|diamonds?|skins?|gift|fire)|giveaway|redeem\s*code)\b", re.I),
    re.compile(r"\b(subscribe|sub4sub|follow\s*me|check\s*my\s*(channel|profile|bio))\b", re.I),
    re.compile(r"(whats?app|telegram|t\.me/|bit\.ly|tinyurl|cutt\.ly)", re.I),
    re.compile(r"\b(betting|casino|1xbet|earn\s*money|daily\s*profit)\b", re.I),
    re.compile(r"\b(dm\s*me|inbox\s*me|link\s*in\s*bio)\b", re.I),
]

# Bare domains — spammers rarely include the scheme, so the URL cleaner misses them.
_BARE_DOMAIN = re.compile(
    r"\b[a-z0-9-]+\.(com|net|org|io|ly|me|in|xyz|link|site|shop)(/\S*)?\b", re.I
)

_SPAM_THRESHOLD = 0.62


@dataclass(slots=True)
class SpamResult:
    is_spam: bool
    score: float
    reasons: list[str]


def analyse(
    cleaned: CleanedText,
    *,
    author_recent_hashes: set[str] | None = None,
    content_hash: str | None = None,
) -> SpamResult:
    score = 0.0
    reasons: list[str] = []
    text = cleaned.clean
    length = len(text)

    if cleaned.urls:
        score += 0.35
        reasons.append("contains_link")
        if len(cleaned.urls) > 1:
            score += 0.15
            reasons.append("multiple_links")
    elif _BARE_DOMAIN.search(cleaned.original):
        score += 0.3
        reasons.append("bare_domain_link")

    # Each additional promotional signal compounds — one phrase is suggestive,
    # three is a bot.
    promo_hits = sum(1 for p in _PROMO_PATTERNS if p.search(cleaned.original))
    if promo_hits:
        score += min(0.8, 0.4 + 0.2 * (promo_hits - 1))
        reasons.append("promotional_phrase")

    # Emoji walls: long messages that are almost entirely emoji.
    if len(cleaned.emojis) >= 8 and length < 10:
        score += 0.3
        reasons.append("emoji_wall")

    if len(cleaned.mentions) >= 4:
        score += 0.3
        reasons.append("mention_spam")

    if len(cleaned.hashtags) >= 6:
        score += 0.25
        reasons.append("hashtag_spam")

    if cleaned.has_repetition and length > 40:
        score += 0.2
        reasons.append("character_repetition")

    if cleaned.uppercase_ratio > 0.85 and length > 40:
        score += 0.15
        reasons.append("shouting")

    # Copypasta by the same author within the recent window.
    if content_hash and author_recent_hashes and content_hash in author_recent_hashes:
        score += 0.45
        reasons.append("repeated_by_author")

    # Very long single-token strings are almost always garbage.
    if cleaned.tokens and max((len(t) for t in cleaned.tokens), default=0) > 45:
        score += 0.2
        reasons.append("token_flood")

    score = min(1.0, score)
    return SpamResult(score >= _SPAM_THRESHOLD, round(score, 3), reasons)
