"""Plan 4 indexing stage: deterministic chunking, embeddings, chunk rows.

Chunks are page-aligned (~400 whitespace tokens, 60-token overlap), indexed into
``document_chunks`` with a pgvector embedding and a computed tsvector fallback.
ParadeDB BM25 is maintained by the ``USING paradedb`` index created in the migration.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..ai.embeddings import EmbeddingProvider, HashEmbeddingProvider, get_embedding_provider
from ..config import Settings
from ..events import record_event
from ..models import (
    Document,
    DocumentChunk,
    DocumentPage,
    ExtractionVersion,
    InvoiceRecord,
    ProcessedCache,
)
from .errors import PipelineError

logger = logging.getLogger(__name__)

CHUNKER_VERSION = "chunk-v1"
_TOKEN_RE = re.compile(r"\S+")
_SEARCH_FIELDS = (
    "document_type",
    "invoice_number",
    "invoice_date",
    "due_date",
    "supplier_name",
    "supplier_tax_id",
    "customer_name",
    "currency",
)
_SEARCH_MONEY_FIELDS = ("subtotal", "tax", "total")


@dataclass(frozen=True)
class ChunkPage:
    page_no: int
    text: str


@dataclass(frozen=True)
class ChunkSpec:
    page_no: int
    chunk_index: int
    content: str
    token_count: int


def chunk_page(
    page_no: int,
    text: str,
    *,
    start_index: int = 0,
    max_tokens: int = 400,
    overlap: int = 60,
) -> list[ChunkSpec]:
    """Split one page's text into overlapping token windows (never crosses pages)."""
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    overlap = max(0, min(overlap, max_tokens - 1))
    spans = [match.span() for match in _TOKEN_RE.finditer(text or "")]
    if not spans:
        return []
    chunks: list[ChunkSpec] = []
    start = 0
    next_index = start_index
    while start < len(spans):
        end = min(start + max_tokens, len(spans))
        content = text[spans[start][0] : spans[end - 1][1]].strip()
        if content:
            chunks.append(
                ChunkSpec(
                    page_no=page_no,
                    chunk_index=next_index,
                    content=content,
                    token_count=end - start,
                )
            )
            next_index += 1
        if end >= len(spans):
            break
        new_start = end - overlap
        start = max(new_start, start + 1)
    return chunks


def chunk_pages(
    pages: Sequence[ChunkPage],
    *,
    max_tokens: int = 400,
    overlap: int = 60,
) -> list[ChunkSpec]:
    chunks: list[ChunkSpec] = []
    next_index = 0
    for page in sorted(pages, key=lambda item: item.page_no):
        page_chunks = chunk_page(
            page.page_no,
            page.text,
            start_index=next_index,
            max_tokens=max_tokens,
            overlap=overlap,
        )
        chunks.extend(page_chunks)
        next_index += len(page_chunks)
    return chunks


def build_search_text(
    datas: Iterable[dict[str, Any]], *, filename: str | None = None, max_chars: int = 200_000
) -> str:
    """Canonical fields + line item descriptions used by ``documents.search_vector``."""
    parts: list[str] = []
    if filename:
        parts.append(filename)
    for data in datas:
        if not isinstance(data, dict):
            continue
        for field in _SEARCH_FIELDS:
            value = data.get(field)
            if value not in (None, ""):
                parts.append(str(value))
        for field in _SEARCH_MONEY_FIELDS:
            value = data.get(field)
            if value is not None:
                parts.append(str(value))
        items = data.get("line_items")
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                description = item.get("description")
                if description:
                    parts.append(str(description))
                amount = item.get("amount")
                if amount is not None:
                    parts.append(str(amount))
    text = " ".join(part for part in parts if part)
    return text[:max_chars]


def refresh_document_search_text(session: Session, doc: Document) -> None:
    """Refresh ``metadata.search_text`` so the generated ``search_vector`` stays current."""
    session.flush()
    rows = session.execute(
        select(InvoiceRecord, ExtractionVersion)
        .join(ExtractionVersion, ExtractionVersion.id == InvoiceRecord.extraction_version_id)
        .where(InvoiceRecord.document_id == doc.id)
        .order_by(InvoiceRecord.record_index)
    ).all()
    datas: list[dict[str, Any]] = []
    for record, version in rows:
        if isinstance(version.data, dict):
            datas.append(version.data)
        else:
            datas.append(
                {
                    "invoice_number": record.invoice_number,
                    "invoice_date": record.invoice_date.isoformat()
                    if record.invoice_date
                    else None,
                    "supplier_name": record.supplier_name,
                    "customer_name": record.customer_name,
                    "currency": record.currency,
                    "total": str(record.total) if record.total is not None else None,
                }
            )
    metadata = dict(doc.doc_metadata) if isinstance(doc.doc_metadata, dict) else {}
    metadata["search_text"] = build_search_text(datas, filename=doc.filename)
    doc.doc_metadata = metadata


def _embedding_cache_key(content: str, model: str) -> str:
    digest = hashlib.sha256(f"{model}|{content}".encode()).hexdigest()
    return f"emb:{digest}"


def _valid_vector(value: Any, dim: int) -> list[float] | None:
    if not isinstance(value, list) or len(value) != dim:
        return None
    try:
        vector = [float(item) for item in value]
    except (TypeError, ValueError):
        return None
    if any(item != item or item in (float("inf"), float("-inf")) for item in vector):
        return None
    return vector


def _embed_and_cache(
    session: Session,
    *,
    document_id: Any,
    provider: EmbeddingProvider,
    specs: Sequence[ChunkSpec],
    existing_embeddings: dict[int, list[float]],
) -> tuple[dict[int, list[float]], int, bool]:
    """Fill missing embeddings, using ``processed_cache``; returns (vectors, reused, failed)."""
    if not specs:
        return existing_embeddings, 0, False
    keys = {spec.chunk_index: _embedding_cache_key(spec.content, provider.model) for spec in specs}
    cache_rows = session.execute(
        select(ProcessedCache.cache_key, ProcessedCache.result).where(
            ProcessedCache.cache_key.in_(list(set(keys.values())))
        )
    ).all()
    cache_map: dict[str, list[float]] = {}
    for cache_key, result in cache_rows:
        if isinstance(result, dict):
            vector = _valid_vector(result.get("embedding"), provider.dim)
            if vector is not None:
                cache_map[str(cache_key)] = vector

    to_embed: list[ChunkSpec] = []
    reused = 0
    for spec in specs:
        cached = cache_map.get(keys[spec.chunk_index])
        if cached is not None:
            existing_embeddings[spec.chunk_index] = cached
            reused += 1
        else:
            to_embed.append(spec)

    if not to_embed:
        return existing_embeddings, reused, False

    try:
        vectors = provider.embed_texts([spec.content for spec in to_embed])
    except Exception:  # noqa: BLE001 - indexing degrades to keyword-only for this doc
        logger.exception("Embedding failed; chunks will be keyword-searchable only")
        return existing_embeddings, reused, True

    if len(vectors) != len(to_embed):
        logger.warning(
            "Embedding provider returned %d vectors for %d chunks", len(vectors), len(to_embed)
        )
        return existing_embeddings, reused, True

    had_invalid = False
    for spec, raw_vector in zip(to_embed, vectors, strict=True):
        vector = _valid_vector(raw_vector, provider.dim)
        if vector is None:
            had_invalid = True
            continue
        existing_embeddings[spec.chunk_index] = vector
        cache_key = keys[spec.chunk_index]
        stmt = (
            pg_insert(ProcessedCache)
            .values(
                cache_key=cache_key,
                document_id=document_id,
                result={"embedding": vector},
            )
            .on_conflict_do_nothing(index_elements=["cache_key"])
        )
        session.execute(stmt)
    return existing_embeddings, reused, had_invalid


def index_document(
    session: Session,
    doc: Document,
    settings: Settings,
    *,
    deadline: float | None = None,
) -> dict[str, Any]:
    """Build/replace ``document_chunks`` for a document; cache embeddings per chunk."""
    started = time.perf_counter()
    pages = session.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == doc.id)
        .order_by(DocumentPage.page_no)
    ).all()
    specs = chunk_pages(
        [ChunkPage(page_no=page.page_no, text=page.text) for page in pages],
        max_tokens=settings.chunk_max_tokens,
        overlap=settings.chunk_overlap_tokens,
    )
    if deadline is not None and time.perf_counter() > deadline:
        raise PipelineError("TIMEOUT", "Document processing exceeded the configured timeout")

    provider = get_embedding_provider(settings)
    existing = session.scalars(
        select(DocumentChunk).where(DocumentChunk.document_id == doc.id)
    ).all()
    existing_by_index = {row.chunk_index: row for row in existing}

    vectors: dict[int, list[float]] = {}
    dirty: list[ChunkSpec] = []
    reused_existing = 0
    for spec in specs:
        old = existing_by_index.get(spec.chunk_index)
        if (
            old is not None
            and old.content == spec.content
            and old.embedding_model == provider.model
            and old.embedding is not None
        ):
            vector = _valid_vector(old.embedding, provider.dim)
            if vector is not None:
                vectors[spec.chunk_index] = vector
                reused_existing += 1
                continue
        dirty.append(spec)

    vectors, reused_cache, embedding_failed = _embed_and_cache(
        session,
        document_id=doc.id,
        provider=provider,
        specs=dirty,
        existing_embeddings=vectors,
    )

    if deadline is not None and time.perf_counter() > deadline:
        raise PipelineError("TIMEOUT", "Document processing exceeded the configured timeout")

    session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    rows: list[DocumentChunk] = []
    for spec in specs:
        vector = vectors.get(spec.chunk_index)
        rows.append(
            DocumentChunk(
                document_id=doc.id,
                page_no=spec.page_no,
                chunk_index=spec.chunk_index,
                content=spec.content,
                token_count=spec.token_count,
                embedding=vector,
                embedding_model=provider.model if vector is not None else None,
            )
        )
    if rows:
        session.add_all(rows)
    session.flush()

    info: dict[str, Any] = {
        "chunker": CHUNKER_VERSION,
        "chunks": len(specs),
        "embedded_chunks": len(vectors),
        "embedding_model": provider.model,
        "embedding_fallback": bool(provider.is_fallback),
        "reused_chunks": reused_existing + reused_cache,
        "embedding_failed": embedding_failed,
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }
    record_event(session, doc.id, "document.indexed", info)
    return info


__all__ = [
    "CHUNKER_VERSION",
    "ChunkPage",
    "ChunkSpec",
    "HashEmbeddingProvider",
    "build_search_text",
    "chunk_page",
    "chunk_pages",
    "index_document",
    "refresh_document_search_text",
]
