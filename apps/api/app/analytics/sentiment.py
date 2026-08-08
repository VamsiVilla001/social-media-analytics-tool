"""Lexicon sentiment with a confidence score.

Deliberately explainable: during a live final an operator must be able to ask "why is
this negative?" and get an answer. Handles negation, intensifiers, emoji polarity and
Hinglish vocabulary. A transformer classifier can be dropped in behind the same
``analyse()`` signature without touching callers.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.analytics.cleaning import CleanedText
from app.analytics.lexicons import (
    DIMINISHERS,
    EMOJI_SENTIMENT,
    INTENSIFIERS,
    NEGATIVE_TERMS,
    NEGATORS,
    POSITIVE_TERMS,
)
from app.core.enums import Sentiment

_NEGATION_WINDOW = 3
_POSITIVE_THRESHOLD = 0.18
_NEGATIVE_THRESHOLD = -0.18


@dataclass(slots=True)
class SentimentResult:
    label: Sentiment
    score: float          # -1.0 … 1.0
    confidence: float     # 0.0 … 1.0
    matched: list[str] = field(default_factory=list)


def _lookup(token: str) -> float:
    if token in POSITIVE_TERMS:
        return POSITIVE_TERMS[token]
    if token in NEGATIVE_TERMS:
        return NEGATIVE_TERMS[token]
    return 0.0


def analyse(cleaned: CleanedText) -> SentimentResult:
    tokens = cleaned.tokens
    total = 0.0
    hits = 0
    matched: list[str] = []

    for index, token in enumerate(tokens):
        weight = _lookup(token)
        if weight == 0.0:
            continue

        multiplier = 1.0
        negated = False
        window = tokens[max(0, index - _NEGATION_WINDOW) : index]
        for previous in window:
            if previous in NEGATORS:
                negated = True
            if previous in INTENSIFIERS:
                multiplier *= INTENSIFIERS[previous]
            elif previous in DIMINISHERS:
                multiplier *= DIMINISHERS[previous]

        value = weight * min(multiplier, 2.0)
        if negated:
            # Negating praise is a stronger signal than negating criticism.
            value = -value * (0.9 if weight > 0 else 0.6)

        total += value
        hits += 1
        matched.append(f"{'-' if negated else ''}{token}")

    emoji_total = 0.0
    emoji_hits = 0
    for emoji in cleaned.emojis[:12]:
        weight = EMOJI_SENTIMENT.get(emoji, 0.0)
        if weight:
            emoji_total += weight
            emoji_hits += 1
            matched.append(emoji)

    if emoji_hits:
        # Emoji carry real signal but should not overwhelm words when both exist.
        emoji_component = emoji_total / emoji_hits
        total += emoji_component * (1.6 if hits == 0 else 0.7)
        hits += emoji_hits

    if hits == 0:
        return SentimentResult(Sentiment.NEUTRAL, 0.0, 0.25, [])

    # Normalise by a soft count so a single strong word is not diluted by a long
    # message, while a pile-on of positives still saturates.
    denominator = max(1.0, hits ** 0.65)
    score = max(-1.0, min(1.0, total / denominator))

    # ALL CAPS amplifies whatever polarity is present.
    if cleaned.uppercase_ratio > 0.7 and len(cleaned.clean) > 6:
        score = max(-1.0, min(1.0, score * 1.15))

    if score >= _POSITIVE_THRESHOLD:
        label = Sentiment.POSITIVE
    elif score <= _NEGATIVE_THRESHOLD:
        label = Sentiment.NEGATIVE
    else:
        label = Sentiment.NEUTRAL

    magnitude = abs(score)
    coverage = min(1.0, hits / 4)
    confidence = round(min(0.98, 0.35 + magnitude * 0.45 + coverage * 0.2), 3)

    return SentimentResult(label, round(score, 4), confidence, matched[:10])
