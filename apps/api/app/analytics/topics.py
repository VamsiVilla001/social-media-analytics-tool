"""Topic discovery.

Two layers, deliberately:

1. **Rule layer** — a canonical taxonomy (Team Performance, Broadcast Production,
   Technical Issues, …) matched by vocabulary. Fast, explainable, available from the
   first message of a session.
2. **Cluster layer** — mini-batch k-means over message embeddings, producing *dynamic*
   topics that the taxonomy never anticipated. Clusters are labelled from their own
   distinctive keywords and mapped onto a canonical category only when the evidence is
   strong; otherwise they stay dynamic.

The system therefore does not depend on the fixed list, which is exactly what the
spec asks for.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import dataclass, field

from app.analytics.lexicons import (
    BROADCAST_TERMS,
    GAME_UPDATE_TERMS,
    MEME_TERMS,
    SPONSOR_HINT_TERMS,
    SPONSOR_SEEDS,
    STOPWORDS,
    TECHNICAL_ISSUE_TERMS,
)

# Vocabulary that signals each canonical topic.
CANONICAL_RULES: dict[str, tuple[str, set[str]]] = {
    "TEAM_PERFORMANCE": (
        "Team Performance",
        {
            "team", "squad", "roster", "lineup", "placement", "points", "rank",
            "standings", "qualify", "qualified", "eliminated", "elimination",
            "finals", "table", "position", "wwcd", "chicken", "win", "won",
            "lost", "loss", "victory", "defeat", "match", "series", "bracket",
        },
    ),
    "PLAYER_PERFORMANCE": (
        "Player Performance",
        {
            "player", "kills", "kill", "frag", "frags", "knock", "knocks",
            "clutch", "clutched", "ace", "mvp", "aim", "reflex", "igl",
            "sniper", "rusher", "support", "carry", "carried", "solo",
            "1v4", "1v3", "1v2", "damage", "kd", "headshot",
        },
    ),
    "GAMEPLAY": (
        "Gameplay",
        {
            "rotation", "zone", "circle", "loot", "drop", "landing", "position",
            "positioning", "strategy", "strat", "push", "rush", "hold", "flank",
            "grenade", "utility", "recoil", "spray", "vehicle", "revive",
            "third party", "hotdrop", "endgame",
        },
    ),
    "BROADCAST_PRODUCTION": ("Broadcast Production", set(BROADCAST_TERMS)),
    "TECHNICAL_ISSUES": ("Technical Issues", set(TECHNICAL_ISSUE_TERMS)),
    "GAME_UPDATES": ("Game Updates", set(GAME_UPDATE_TERMS)),
    "MEMES": ("Memes", set(MEME_TERMS)),
    "SPONSORS": ("Sponsors", set(SPONSOR_SEEDS) | set(SPONSOR_HINT_TERMS)),
    "COMMUNITY_FEEDBACK": (
        "Community Feedback",
        {
            "please", "request", "suggestion", "suggest", "feedback", "should",
            "improve", "fix", "why", "unfair", "biased", "complaint", "poll",
            "bring back", "next time", "organiser", "organizer", "schedule",
            "timing", "late", "delay",
        },
    ),
    "GENERAL_CHAT": ("General Chat", set()),
}

CATEGORY_ORDER = list(CANONICAL_RULES.keys())


@dataclass(slots=True)
class TopicAssignment:
    topic_key: str
    name: str
    category: str
    confidence: float


@dataclass(slots=True)
class DiscoveredTopic:
    topic_key: str
    name: str
    category: str
    keywords: list[str]
    message_ids: list[int] = field(default_factory=list)
    is_dynamic: bool = False

    @property
    def size(self) -> int:
        return len(self.message_ids)


def classify_rules(tokens: list[str], text: str) -> TopicAssignment:
    """Single-message classification. Always returns something."""
    lowered = f" {text.lower()} "
    scores: dict[str, float] = {}

    for key, (name, vocabulary) in CANONICAL_RULES.items():
        if not vocabulary:
            continue
        score = 0.0
        for term in vocabulary:
            if " " in term:
                if term in lowered:
                    score += 1.5
            elif term in tokens:
                score += 1.0
        if score:
            scores[key] = score

    if not scores:
        return TopicAssignment("GENERAL_CHAT", "General Chat", "GENERAL_CHAT", 0.3)

    key, score = max(scores.items(), key=lambda kv: kv[1])
    total = sum(scores.values())
    confidence = round(min(0.95, 0.4 + (score / total) * 0.55), 3)
    return TopicAssignment(key, CANONICAL_RULES[key][0], key, confidence)


# --------------------------------------------------------------------------
# Clustering
# --------------------------------------------------------------------------


def _kmeans(
    vectors: list[list[float]], k: int, *, iterations: int = 25, seed: int = 17
) -> list[int]:
    """Compact k-means++ on unit vectors. numpy-free so the worker stays light."""
    n = len(vectors)
    dim = len(vectors[0])
    rng = random.Random(seed)

    # k-means++ seeding
    centroids: list[list[float]] = [list(vectors[rng.randrange(n)])]
    for _ in range(1, k):
        distances = []
        for vector in vectors:
            best = min(
                sum((a - b) ** 2 for a, b in zip(vector, c)) for c in centroids
            )
            distances.append(best)
        total = sum(distances) or 1.0
        threshold = rng.random() * total
        cumulative = 0.0
        chosen = vectors[-1]
        for vector, distance in zip(vectors, distances):
            cumulative += distance
            if cumulative >= threshold:
                chosen = vector
                break
        centroids.append(list(chosen))

    assignments = [0] * n
    for _ in range(iterations):
        moved = False
        for index, vector in enumerate(vectors):
            best_index, best_distance = 0, float("inf")
            for cluster_index, centroid in enumerate(centroids):
                distance = sum((a - b) ** 2 for a, b in zip(vector, centroid))
                if distance < best_distance:
                    best_index, best_distance = cluster_index, distance
            if assignments[index] != best_index:
                assignments[index] = best_index
                moved = True

        sums = [[0.0] * dim for _ in range(k)]
        counts = [0] * k
        for vector, cluster_index in zip(vectors, assignments):
            counts[cluster_index] += 1
            target = sums[cluster_index]
            for d, value in enumerate(vector):
                target[d] += value
        for cluster_index in range(k):
            if counts[cluster_index] == 0:
                centroids[cluster_index] = list(vectors[rng.randrange(n)])
                continue
            norm = math.sqrt(sum(v * v for v in sums[cluster_index])) or 1.0
            centroids[cluster_index] = [
                v / norm for v in sums[cluster_index]
            ]
        if not moved:
            break

    return assignments


def _label_cluster(
    token_lists: list[list[str]], global_counts: Counter
) -> tuple[str, list[str]]:
    """Label from terms that are distinctive for the cluster, not merely frequent."""
    local = Counter()
    for tokens in token_lists:
        local.update(
            t for t in set(tokens) if t not in STOPWORDS and len(t) >= 3 and not t.isdigit()
        )
    if not local:
        return "General Chat", []

    total_local = sum(local.values()) or 1
    total_global = sum(global_counts.values()) or 1
    scored: list[tuple[str, float]] = []
    for term, count in local.items():
        if count < 2:
            continue
        local_rate = count / total_local
        global_rate = (global_counts.get(term, 0) + 1) / total_global
        scored.append((term, local_rate / global_rate))

    scored.sort(key=lambda kv: kv[1], reverse=True)
    keywords = [term for term, _ in scored[:8]]
    if not keywords:
        keywords = [term for term, _ in local.most_common(5)]
    label = " / ".join(keywords[:3]).title() if keywords else "General Chat"
    return label, keywords


def discover(
    *,
    message_ids: list[int],
    vectors: list[list[float]],
    token_lists: list[list[str]],
    texts: list[str],
    max_clusters: int = 8,
    min_messages: int = 40,
) -> list[DiscoveredTopic]:
    """Cluster a session and return topics ordered by size."""
    if len(message_ids) < min_messages or not vectors:
        # Not enough data to cluster meaningfully — fall back to rules only.
        buckets: dict[str, DiscoveredTopic] = {}
        for message_id, tokens, text in zip(message_ids, token_lists, texts):
            assignment = classify_rules(tokens, text)
            topic = buckets.setdefault(
                assignment.topic_key,
                DiscoveredTopic(
                    topic_key=assignment.topic_key,
                    name=assignment.name,
                    category=assignment.category,
                    keywords=[],
                ),
            )
            topic.message_ids.append(message_id)
        for topic in buckets.values():
            indices = [message_ids.index(m) for m in topic.message_ids[:200]]
            counter = Counter()
            for i in indices:
                counter.update(
                    t for t in token_lists[i] if t not in STOPWORDS and len(t) >= 3
                )
            topic.keywords = [w for w, _ in counter.most_common(8)]
        return sorted(buckets.values(), key=lambda t: t.size, reverse=True)

    k = max(2, min(max_clusters, int(math.sqrt(len(message_ids) / 2)) or 2))
    assignments = _kmeans(vectors, k)

    global_counts = Counter()
    for tokens in token_lists:
        global_counts.update(
            t for t in set(tokens) if t not in STOPWORDS and len(t) >= 3
        )

    grouped: dict[int, list[int]] = {}
    for index, cluster_index in enumerate(assignments):
        grouped.setdefault(cluster_index, []).append(index)

    topics: list[DiscoveredTopic] = []
    for order, (cluster_index, indices) in enumerate(
        sorted(grouped.items(), key=lambda kv: len(kv[1]), reverse=True)
    ):
        cluster_tokens = [token_lists[i] for i in indices]
        cluster_texts = [texts[i] for i in indices]
        label, keywords = _label_cluster(cluster_tokens, global_counts)

        # Vote the cluster onto a canonical category; keep it dynamic if the vote is weak.
        votes = Counter(
            classify_rules(tokens, text).topic_key
            for tokens, text in zip(cluster_tokens[:400], cluster_texts[:400])
        )
        top_category, top_votes = votes.most_common(1)[0]
        share = top_votes / max(1, sum(votes.values()))
        is_dynamic = share < 0.45 or top_category == "GENERAL_CHAT"

        name = (
            CANONICAL_RULES[top_category][0]
            if not is_dynamic
            else (label or f"Topic {order + 1}")
        )
        topics.append(
            DiscoveredTopic(
                topic_key=f"topic_{order + 1:02d}",
                name=name,
                category=top_category,
                keywords=keywords,
                message_ids=[message_ids[i] for i in indices],
                is_dynamic=is_dynamic,
            )
        )

    return topics
