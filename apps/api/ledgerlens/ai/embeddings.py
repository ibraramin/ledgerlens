"""Local embedding + reranker providers (Plan 4).

Primary path uses the cached fastembed ONNX models (embeddinggemma-300m 768d,
bge-reranker-base). No network download happens at runtime: when the model files are
not present (or fastembed cannot load them) the pipeline degrades to a deterministic
hashed bag-of-words embedder and a lexical reranker so ingestion/search still works
offline. The active model id is persisted per chunk so semantic search only compares
vectors produced by the same model.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from ..config import Settings

logger = logging.getLogger(__name__)

_MODEL_CACHE_HINTS: dict[str, tuple[str, ...]] = {
    "google/embeddinggemma-300m": ("models--onnx-community--embeddinggemma-300m-ONNX",),
    "BAAI/bge-small-en-v1.5": (
        "models--Qdrant--bge-small-en-v1.5-onnx-Q",
        "models--BAAI--bge-small-en-v1.5",
    ),
    "BAAI/bge-reranker-base": ("models--BAAI--bge-reranker-base",),
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class EmbeddingProvider(Protocol):
    model: str
    dim: int
    is_fallback: bool

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    model: str
    is_fallback: bool

    def score(self, query: str, documents: Sequence[str]) -> list[float]: ...


def _cache_has_model(cache_dir: Path, model_name: str) -> bool:
    hints = _MODEL_CACHE_HINTS.get(model_name)
    roots = [cache_dir / name for name in hints] if hints else [cache_dir]
    return any(root.is_dir() and any(root.rglob("*.onnx")) for root in roots)


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _hash_feature(token: str, dim: int) -> int:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % dim


class HashEmbeddingProvider:
    """Deterministic 768-d hashed token/trigram embedder used as an offline fallback."""

    def __init__(self, dim: int = 768) -> None:
        if dim <= 0:
            raise ValueError("embedding dimension must be positive")
        self.dim = dim
        self.model = f"hash-{dim}-v1"
        self.is_fallback = True

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for token in _tokenize(text):
            vector[_hash_feature(f"w:{token}", self.dim)] += 1.0
            padded = f"^{token}$"
            for index in range(max(0, len(padded) - 2)):
                vector[_hash_feature(f"c:{padded[index:index + 3]}", self.dim)] += 0.25
        norm = math.sqrt(sum(value * value for value in vector))
        if norm > 0:
            vector = [value / norm for value in vector]
        return vector

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed_one(text)


class FastEmbedProvider:
    """fastembed ONNX passage/query embeddings (embeddinggemma-300m by default)."""

    def __init__(self, model_name: str, cache_dir: Path, dim: int, batch_size: int) -> None:
        if not _cache_has_model(cache_dir, model_name):
            raise RuntimeError(f"embedding model '{model_name}' is not cached in {cache_dir}")
        from fastembed import TextEmbedding

        self.model = model_name
        self.is_fallback = False
        self._batch_size = max(1, int(batch_size))
        self._model = TextEmbedding(
            model_name=model_name, cache_dir=str(cache_dir), cuda=False
        )
        probe = list(self._model.embed(["dimension probe"]))
        actual_dim = len(probe[0]) if probe else 0
        if actual_dim <= 0 or actual_dim != dim:
            raise RuntimeError(
                f"embedding dimension mismatch for {model_name}: expected {dim}, got {actual_dim}"
            )
        self.dim = actual_dim

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._model.passage_embed(
            list(texts), batch_size=self._batch_size
        )
        return [[float(value) for value in vector] for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        vectors = list(self._model.query_embed([text]))
        if not vectors:
            raise RuntimeError("embedding provider returned no query vector")
        return [float(value) for value in vectors[0]]


class LexicalReranker:
    """Deterministic lexical-overlap fallback for the cross-encoder reranker."""

    def __init__(self) -> None:
        self.model = "lexical-overlap-v1"
        self.is_fallback = True

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        terms = list(dict.fromkeys(_tokenize(query)))
        if not terms:
            return [0.0 for _ in documents]
        scores: list[float] = []
        for document in documents:
            haystack = set(_tokenize(document))
            hits = sum(1 for term in terms if term in haystack)
            scores.append(round(hits / len(terms), 6))
        return scores


class FastEmbedReranker:
    """bge-reranker-base cross-encoder scores via fastembed ONNX."""

    def __init__(self, model_name: str, cache_dir: Path) -> None:
        if not _cache_has_model(cache_dir, model_name):
            raise RuntimeError(f"reranker model '{model_name}' is not cached in {cache_dir}")
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model = model_name
        self.is_fallback = False
        self._model = TextCrossEncoder(
            model_name=model_name, cache_dir=str(cache_dir), cuda=False
        )

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        if not documents:
            return []
        scores = self._model.rerank(query, list(documents))
        return [float(value) for value in scores]


@lru_cache(maxsize=8)
def _embedding_provider_cached(
    provider: str,
    model: str,
    dim: int,
    cache_dir: str,
    batch_size: int,
    hash_fallback: bool,
) -> EmbeddingProvider:
    if provider == "hash":
        return HashEmbeddingProvider(dim)
    if provider == "fastembed":
        try:
            return FastEmbedProvider(model, Path(cache_dir), dim, batch_size)
        except Exception as exc:  # noqa: BLE001 - model/runtime failures degrade gracefully
            if not hash_fallback:
                raise
            logger.warning("Falling back to hash embeddings: %s", exc)
            return HashEmbeddingProvider(dim)
    raise ValueError(f"unknown embeddings provider: {provider!r}")


def get_embedding_provider(settings: Settings) -> EmbeddingProvider:
    return _embedding_provider_cached(
        settings.embeddings_provider,
        settings.embeddings_model,
        settings.embeddings_dim,
        str(settings.embeddings_cache_dir),
        settings.embeddings_batch_size,
        settings.embeddings_hash_fallback,
    )


@lru_cache(maxsize=8)
def _reranker_cached(
    provider: str,
    model: str,
    cache_dir: str,
    lexical_fallback: bool,
) -> Reranker:
    if provider == "lexical":
        return LexicalReranker()
    if provider == "fastembed":
        try:
            return FastEmbedReranker(model, Path(cache_dir))
        except Exception as exc:  # noqa: BLE001 - model/runtime failures degrade gracefully
            if not lexical_fallback:
                raise
            logger.warning("Falling back to lexical reranker: %s", exc)
            return LexicalReranker()
    raise ValueError(f"unknown reranker provider: {provider!r}")


def get_reranker(settings: Settings) -> Reranker:
    return _reranker_cached(
        settings.reranker_provider,
        settings.reranker_model,
        str(settings.embeddings_cache_dir),
        settings.reranker_lexical_fallback,
    )


def reset_provider_cache() -> None:
    """Clear cached providers (tests / settings changes)."""
    _embedding_provider_cached.cache_clear()
    _reranker_cached.cache_clear()


def embedding_health() -> dict[str, Any]:
    return {
        "providers_cached": _embedding_provider_cached.cache_info().currsize,
        "rerankers_cached": _reranker_cached.cache_info().currsize,
    }


__all__ = [
    "EmbeddingProvider",
    "FastEmbedProvider",
    "FastEmbedReranker",
    "HashEmbeddingProvider",
    "LexicalReranker",
    "Reranker",
    "embedding_health",
    "get_embedding_provider",
    "get_reranker",
    "reset_provider_cache",
]
