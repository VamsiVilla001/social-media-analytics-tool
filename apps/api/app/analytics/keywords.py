"""Keyword and entity extraction.

Produces two things per message: a small keyword list (stored on the row) and typed
entity mentions (teams, players, games, sponsors, broadcast terms) that the session
rollup aggregates into "trending" panels.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from app.analytics.cleaning import CleanedText
from app.analytics.lexicons import (
    BROADCAST_TERMS,
    GAME_SEEDS,
    GAME_UPDATE_TERMS,
    MEME_TERMS,
    PLAYER_SEEDS,
    SPONSOR_HINT_TERMS,
    SPONSOR_SEEDS,
    STOPWORDS,
    TEAM_SEEDS,
    TECHNICAL_ISSUE_TERMS,
)

MIN_TOKEN_LENGTH = 3
MAX_KEYWORDS = 8


@dataclass(slots=True)
class Gazetteer:
    """Seed vocabulary plus whatever the operator entered in session metadata."""

    teams: set[str] = field(default_factory=lambda: set(TEAM_SEEDS))
    players: set[str] = field(default_factory=lambda: set(PLAYER_SEEDS))
    games: set[str] = field(default_factory=lambda: set(GAME_SEEDS))
    sponsors: set[str] = field(default_factory=lambda: set(SPONSOR_SEEDS))

    @classmethod
    def from_metadata(cls, metadata: dict | None) -> "Gazetteer":
        gazetteer = cls()
        metadata = metadata or {}
        for key, target in (
            ("teams", gazetteer.teams),
            ("players", gazetteer.players),
            ("sponsors", gazetteer.sponsors),
        ):
            for value in metadata.get(key) or []:
                if isinstance(value, str) and value.strip():
                    target.add(value.strip().lower())
        game = metadata.get("game")
        if isinstance(game, str) and game.strip():
            gazetteer.games.add(game.strip().lower())
        return gazetteer


@dataclass(slots=True)
class KeywordResult:
    keywords: list[str] = field(default_factory=list)
    hashtags: list[str] = field(default_factory=list)
    teams: list[str] = field(default_factory=list)
    players: list[str] = field(default_factory=list)
    games: list[str] = field(default_factory=list)
    sponsors: list[str] = field(default_factory=list)
    broadcast_terms: list[str] = field(default_factory=list)
    technical_terms: list[str] = field(default_factory=list)
    meme_terms: list[str] = field(default_factory=list)
    update_terms: list[str] = field(default_factory=list)

    def as_entities(self) -> dict[str, list[str]]:
        payload = {
            "teams": self.teams,
            "players": self.players,
            "games": self.games,
            "sponsors": self.sponsors,
            "broadcast": self.broadcast_terms,
            "technical": self.technical_terms,
            "memes": self.meme_terms,
            "updates": self.update_terms,
            "hashtags": self.hashtags,
        }
        return {k: v for k, v in payload.items() if v}


def _phrase_hits(text: str, vocabulary: set[str]) -> list[str]:
    """Matches multi-word entries ("team soul") as well as single tokens.

    Two properties matter here and neither is free:

    * **Deterministic** — iterating the set directly makes the output order depend on
      hash randomisation, which then leaks into stored keyword lists and analytics.
    * **Longest match wins** — "soul" and "team soul" are both in the gazetteer, and
      reporting both double-counts one mention. A shorter hit contained in a longer
      one is dropped.
    """
    lowered = f" {text.lower()} "
    hits: list[str] = []
    for entry in sorted(vocabulary, key=lambda value: (-len(value), value)):
        if f" {entry} " not in lowered:
            continue
        if any(entry != longer and f" {entry} " in f" {longer} " for longer in hits):
            continue
        hits.append(entry)
    return hits


def extract(cleaned: CleanedText, gazetteer: Gazetteer | None = None) -> KeywordResult:
    gazetteer = gazetteer or Gazetteer()
    text = cleaned.clean
    tokens = cleaned.tokens

    counts = Counter(
        token
        for token in tokens
        if len(token) >= MIN_TOKEN_LENGTH
        and token not in STOPWORDS
        and not token.isdigit()
    )
    keywords = [word for word, _ in counts.most_common(MAX_KEYWORDS)]

    result = KeywordResult(
        keywords=keywords,
        hashtags=cleaned.hashtags[:6],
        teams=_phrase_hits(text, gazetteer.teams),
        players=_phrase_hits(text, gazetteer.players),
        games=_phrase_hits(text, gazetteer.games),
        sponsors=_phrase_hits(text, gazetteer.sponsors),
        broadcast_terms=_phrase_hits(text, BROADCAST_TERMS),
        technical_terms=_phrase_hits(text, TECHNICAL_ISSUE_TERMS),
        meme_terms=_phrase_hits(text, MEME_TERMS),
        update_terms=_phrase_hits(text, GAME_UPDATE_TERMS),
    )

    if not result.sponsors and _phrase_hits(text, SPONSOR_HINT_TERMS):
        result.sponsors = ["(unnamed sponsor mention)"]

    # Entity mentions are the most interesting keywords — promote them.
    promoted = result.teams + result.players + result.games
    if promoted:
        merged = promoted + [k for k in result.keywords if k not in promoted]
        result.keywords = merged[:MAX_KEYWORDS]

    return result
