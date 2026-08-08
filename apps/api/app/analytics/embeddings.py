"""Pluggable embedding providers.

Default is a deterministic hashing embedder: no model download, no GPU, works offline,
and is stable across restarts (important — stored vectors must stay comparable). It is
good enough for clustering short chat messages. Swap in sentence-transformers with
``EMBEDDING_PROVIDER=sentence_transformers`` when the extra dependency is acceptable.
"""

from __future__ import annotations

import hashlib
import logging
import math
from typing import Protocol

from app.analytics.cleaning import tokenize
from app.core.config import settings

log = logging.getLogger(__name__)


class EmbeddingProvider(Protocol):
    dim: int
    name: str

    def encode(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbedder:
    """Character n-gram + word feature hashing, L2 normalised.

    Robust to the spelling variance of chat ("clutchhh", "kalch") because it mixes
    word-level and character-trigram features.
    """

    name = "local-hashing-v1"

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def _bucket(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        index = value % self.dim
        sign = 1.0 if (value >> 63) & 1 else -1.0
        return index, sign

    def encode_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        tokens = tokenize(text)
        if not tokens:
            return vector

        for token in tokens:
            index, sign = self._bucket(f"w:{token}")
            vector[index] += sign * 1.0
            padded = f"^{token}$"
            for i in range(len(padded) - 2):
                idx, sgn = self._bucket(f"c:{padded[i : i + 3]}")
                vector[idx] += sgn * 0.35

        for first, second in zip(tokens, tokens[1:]):
            index, sign = self._bucket(f"b:{first}_{second}")
            vector[index] += sign * 0.6

        norm = math.sqrt(sum(v * v for v in vector))
        if norm > 0:
            vector = [v / norm for v in vector]
        return vector

    def encode(self, texts: list[str]) -> list[list[float]]:
        return [self.encode_one(text) for text in texts]


class SentenceTransformerEmbedder:
    """Optional higher-quality provider. Imported lazily so it is never a hard dep."""

    name = "sentence-transformers"

    def __init__(self, model_name: str) -> None:
        from sentence_transformers import SentenceTransformer  # type: ignore

        self._model = SentenceTransformer(model_name)
        self.dim = int(self._model.get_sentence_embedding_dimension())
        self.name = f"sentence-transformers:{model_name}"

    def encode(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        )
        return [list(map(float, v)) for v in vectors]


_provider: EmbeddingProvider | None = None


def get_provider() -> EmbeddingProvider:
    global _provider
    if _provider is not None:
        return _provider

    if settings.embedding_provider == "sentence_transformers":
        try:
            _provider = SentenceTransformerEmbedder(settings.embedding_model)
            log.info("embeddings: using %s (dim=%d)", _provider.name, _provider.dim)
            return _provider
        except Exception as exc:
            log.warning(
                "sentence-transformers unavailable (%s) — falling back to the local "
                "hashing embedder",
                exc,
            )

    _provider = HashingEmbedder(settings.embedding_dim)
    log.info("embeddings: using %s (dim=%d)", _provider.name, _provider.dim)
    return _provider


def encode(texts: list[str]) -> list[list[float]]:
    return get_provider().encode(texts)


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)
