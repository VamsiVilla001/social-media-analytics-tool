"""JSON schemas the model is constrained to. Structured output, not free text."""

from __future__ import annotations

from typing import Any


def _string_list(description: str, max_items: int = 12) -> dict[str, Any]:
    return {
        "type": "array",
        "description": description,
        "maxItems": max_items,
        "items": {"type": "string"},
    }


_TOPIC_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "name": {"type": "string"},
        "share_pct": {"type": "number"},
        "what_was_said": {"type": "string"},
    },
    "required": ["name", "share_pct", "what_was_said"],
}

_MOMENT_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "timestamp": {"type": "string", "description": "ISO timestamp or HH:MM:SS"},
        "what_happened": {"type": "string"},
        "chat_reaction": {"type": "string"},
        "evidence": {"type": "string", "description": "Keywords or a quoted message"},
    },
    "required": ["timestamp", "what_happened", "chat_reaction", "evidence"],
}

_MENTION_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "name": {"type": "string"},
        "mentions": {"type": "integer"},
        "sentiment": {"type": "string", "enum": ["POSITIVE", "NEUTRAL", "NEGATIVE", "MIXED"]},
        "note": {"type": "string"},
    },
    "required": ["name", "mentions", "sentiment", "note"],
}

SESSION_SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "headline": {
            "type": "string",
            "description": "One sentence an ops lead can read at a glance",
        },
        "overall_summary": {"type": "string"},
        "audience_reaction": {"type": "string"},
        "main_topics": {"type": "array", "maxItems": 10, "items": _TOPIC_ITEM},
        "trending_teams": {"type": "array", "maxItems": 10, "items": _MENTION_ITEM},
        "trending_players": {"type": "array", "maxItems": 10, "items": _MENTION_ITEM},
        "positive_reactions": _string_list("What the audience praised"),
        "negative_feedback": _string_list("What the audience criticised"),
        "broadcast_feedback": _string_list("Production, casting and presentation feedback"),
        "technical_complaints": _string_list("Lag, audio, quality and stream issues"),
        "sponsor_mentions": _string_list("Sponsor and brand chatter"),
        "memes_and_trends": _string_list("Memes, copypasta and running jokes"),
        "community_requests": _string_list("Concrete asks and suggestions from chat"),
        "important_moments": {"type": "array", "maxItems": 12, "items": _MOMENT_ITEM},
        "data_caveats": {
            "type": "string",
            "description": "State plainly where the evidence was thin",
        },
    },
    "required": [
        "headline",
        "overall_summary",
        "audience_reaction",
        "main_topics",
        "trending_teams",
        "trending_players",
        "positive_reactions",
        "negative_feedback",
        "broadcast_feedback",
        "technical_complaints",
        "sponsor_mentions",
        "memes_and_trends",
        "community_requests",
        "important_moments",
        "data_caveats",
    ],
}

EVENT_SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "headline": {"type": "string"},
        "overall_summary": {"type": "string"},
        "audience_reaction": {"type": "string"},
        "narrative_arc": {
            "type": "string",
            "description": "How audience mood moved across sessions",
        },
        "main_topics": {"type": "array", "maxItems": 10, "items": _TOPIC_ITEM},
        "trending_teams": {"type": "array", "maxItems": 12, "items": _MENTION_ITEM},
        "trending_players": {"type": "array", "maxItems": 12, "items": _MENTION_ITEM},
        "session_highlights": {
            "type": "array",
            "maxItems": 20,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "session": {"type": "string"},
                    "highlight": {"type": "string"},
                },
                "required": ["session", "highlight"],
            },
        },
        "positive_reactions": _string_list("Recurring praise across the event"),
        "negative_feedback": _string_list("Recurring criticism across the event"),
        "broadcast_feedback": _string_list("Production feedback across the event"),
        "technical_complaints": _string_list("Recurring technical issues"),
        "sponsor_mentions": _string_list("Sponsor and brand chatter"),
        "memes_and_trends": _string_list("Memes that persisted across sessions"),
        "recommendations": _string_list("Actions for the next event", 10),
        "data_caveats": {"type": "string"},
    },
    "required": [
        "headline",
        "overall_summary",
        "audience_reaction",
        "narrative_arc",
        "main_topics",
        "trending_teams",
        "trending_players",
        "session_highlights",
        "positive_reactions",
        "negative_feedback",
        "broadcast_feedback",
        "technical_complaints",
        "sponsor_mentions",
        "memes_and_trends",
        "recommendations",
        "data_caveats",
    ],
}

SPIKE_EXPLANATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "likely_cause": {"type": "string"},
        "confidence": {"type": "string", "enum": ["HIGH", "MEDIUM", "LOW"]},
        "evidence": _string_list("Keywords or quoted messages supporting the call", 6),
    },
    "required": ["likely_cause", "confidence", "evidence"],
}
