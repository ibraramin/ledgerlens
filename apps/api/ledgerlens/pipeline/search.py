"""Hybrid search helpers: BM25, pgvector, RRF fusion, rerank, snippets, keyset cursors."""

from __future__ import annotations

import base64
import binascii
import contextlib
import json
import logging
import math
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import ColumnElement, String, bindparam, cast, func, literal, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..dbtypes import Vector
from ..models import Document, DocumentChunk

logger = logging.getLogger(__name__)

_QUERY_TERM_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
_MAX_QUERY_TERMS = 32


@dataclass
class ChunkCandidate:
    chunk_id: int
    document_id: uuid.UUID
    page_no: int
    chunk_index: int
    content: str
    bm25: float | None = None
    vector: float | None = None
    rrf: float | None = None
    rerank: float | None = None
    score: float = 0.0

    def with_score(self, score: float) -> ChunkCandidate:
        return replace(self, score=float(score))


def sanitize_lexical_query(query: str) -> str:
    """Extract safe lexical terms (what the BM25 query parser accepts)."""
    terms: list[str] = []
    for match in _QUERY_TERM_RE.finditer(query or ""):
        term = match.group(0).strip("._/-")
        if not term:
            continue
        term = term[:100]
        terms.append(term)
        if len(terms) >= _MAX_QUERY_TERMS:
            break
    return " ".join(terms)


def make_snippet(content: str, query: str, max_chars: int = 260) -> str:
    collapsed = " ".join((content or "").split())
    if not collapsed:
        return ""
    terms = [term.lower() for term in _QUERY_TERM_RE.findall(query or "")]
    if not terms:
        return collapsed[:max_chars] + ("…" if len(collapsed) > max_chars else "")
    lowered = collapsed.lower()
    position = -1
    for term in terms:
        found = lowered.find(term)
        if found >= 0 and (position < 0 or found < position):
            position = found
    if position < 0:
        return collapsed[:max_chars] + ("…" if len(collapsed) > max_chars else "")
    start = max(0, position - 80)
    end = min(len(collapsed), start + max_chars)
    if end - start < max_chars:
        start = max(0, end - max_chars)
    snippet = collapsed[start:end]
    if start > 0:
        snippet = "…" + snippet
    if end < len(collapsed):
        snippet = snippet + "…"
    return snippet


def _score_value(candidate: ChunkCandidate, leg: str) -> float:
    value = getattr(candidate, leg)
    if value is None:
        return 0.0
    return float(value)


def group_best_by_document(
    candidates: Sequence[ChunkCandidate], leg: str
) -> list[ChunkCandidate]:
    best: dict[uuid.UUID, ChunkCandidate] = {}
    for candidate in candidates:
        score = _score_value(candidate, leg)
        current = best.get(candidate.document_id)
        if current is None:
            best[candidate.document_id] = candidate
            continue
        current_score = _score_value(current, leg)
        if score > current_score or (
            score == current_score and candidate.chunk_id < current.chunk_id
        ):
            best[candidate.document_id] = candidate
    return sorted(
        best.values(),
        key=lambda item: (-_score_value(item, leg), str(item.document_id)),
    )


def rrf_fuse(
    keyword: Sequence[ChunkCandidate],
    semantic: Sequence[ChunkCandidate],
    *,
    k: int = 60,
) -> list[ChunkCandidate]:
    """Reciprocal Rank Fusion over document-level ranked lists (1-based ranks)."""
    keyword_by_doc = {item.document_id: (index + 1, item) for index, item in enumerate(keyword)}
    semantic_by_doc = {item.document_id: (index + 1, item) for index, item in enumerate(semantic)}
    doc_ids = set(keyword_by_doc) | set(semantic_by_doc)
    fused: list[ChunkCandidate] = []
    for doc_id in doc_ids:
        keyword_entry = keyword_by_doc.get(doc_id)
        semantic_entry = semantic_by_doc.get(doc_id)
        keyword_contribution = 1.0 / (k + keyword_entry[0]) if keyword_entry else 0.0
        semantic_contribution = 1.0 / (k + semantic_entry[0]) if semantic_entry else 0.0
        bm25 = keyword_entry[1].bm25 if keyword_entry else None
        vector = semantic_entry[1].vector if semantic_entry else None
        if keyword_entry is not None and (
            semantic_entry is None or keyword_contribution >= semantic_contribution
        ):
            base = keyword_entry[1]
        elif semantic_entry is not None:
            base = semantic_entry[1]
        else:  # pragma: no cover - every doc has at least one leg
            continue
        fused.append(
            replace(
                base,
                bm25=bm25,
                vector=vector,
                rrf=keyword_contribution + semantic_contribution,
                rerank=None,
                score=keyword_contribution + semantic_contribution,
            )
        )
    fused.sort(key=lambda item: (-(item.rrf or 0.0), str(item.document_id)))
    return fused


def apply_rerank(
    candidates: Sequence[ChunkCandidate],
    query: str,
    reranker: Any,
    *,
    top_k: int = 25,
) -> tuple[list[ChunkCandidate], bool]:
    """Rerank the top ``top_k`` candidates (rest keep base order); returns (list, applied)."""
    if not candidates:
        return [], False
    ordered = list(candidates)
    head = ordered[: max(0, top_k)]
    tail = ordered[max(0, top_k) :]
    if not head:
        return ordered, False
    try:
        scores = reranker.score(query, [item.content for item in head])
    except Exception:  # noqa: BLE001 - optional reranker failure must not break search
        logger.exception("Reranker failed; keeping base ranking")
        return ordered, False
    if len(scores) != len(head):
        logger.warning("Reranker returned %d scores for %d docs", len(scores), len(head))
        return ordered, False
    reranked = [
        replace(item, rerank=float(score), score=float(score))
        for item, score in zip(head, scores, strict=True)
    ]
    reranked.sort(key=lambda item: (-(item.rerank or 0.0), str(item.document_id)))
    return reranked + tail, True


def encode_cursor(item: ChunkCandidate, *, context: str | None = None) -> str:
    payload: dict[str, Any] = {"s": item.score, "d": str(item.document_id)}
    if context:
        payload["c"] = context
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def encode_rank_cursor(next_index: int, *, context: str | None = None) -> str:
    """Position cursor for reranked result lists (cross-encoder vs RRF score scales differ)."""
    payload: dict[str, Any] = {"n": int(next_index)}
    if context:
        payload["c"] = context
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _check_cursor_context(payload: dict[str, Any], context: str | None) -> None:
    if context is not None and payload.get("c") != context:
        raise ValueError("search cursor does not match this query")


def decode_rank_cursor(cursor: str, *, context: str | None = None) -> int:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        payload = json.loads(raw.decode("utf-8"))
        index = int(payload["n"])
    except (ValueError, KeyError, TypeError, binascii.Error, json.JSONDecodeError) as exc:
        raise ValueError("invalid search cursor") from exc
    _check_cursor_context(payload, context)
    if index < 0:
        raise ValueError("invalid search cursor")
    return index


def decode_cursor(cursor: str, *, context: str | None = None) -> tuple[float, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        payload = json.loads(raw.decode("utf-8"))
        score = float(payload["s"])
        doc_id = str(uuid.UUID(str(payload["d"])))
    except (ValueError, KeyError, TypeError, binascii.Error, json.JSONDecodeError) as exc:
        raise ValueError("invalid search cursor") from exc
    _check_cursor_context(payload, context)
    if not math.isfinite(score):
        raise ValueError("invalid search cursor")
    return score, doc_id


def apply_cursor(
    candidates: Sequence[ChunkCandidate],
    cursor: str | None,
    *,
    context: str | None = None,
) -> list[ChunkCandidate]:
    if not cursor:
        return list(candidates)
    after_score, after_doc = decode_cursor(cursor, context=context)
    filtered: list[ChunkCandidate] = []
    for item in candidates:
        after_same_score = item.score == after_score and str(item.document_id) > after_doc
        if item.score < after_score or after_same_score:
            filtered.append(item)
    return filtered


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(item)) for item in vector) + "]"


def lexical_backend_available(session: Session) -> bool:
    try:
        return bool(
            session.scalar(
                text("SELECT 1 FROM pg_extension WHERE extname = 'pg_search'")
            )
        )
    except SQLAlchemyError:
        return False


def _canonical_search_candidates(
    session: Session,
    terms: str,
    conditions: Sequence[ColumnElement[bool]],
    *,
    limit: int,
) -> list[ChunkCandidate]:
    """Document-level keyword leg over ``documents.search_vector`` (canonical fields).

    This catches values that exist only in the canonical extraction envelope — e.g. a
    manually corrected supplier name that does not appear in the page text/chunks.
    """
    if not terms:
        return []
    ts_query = func.websearch_to_tsquery("simple", terms)
    rank_expr = func.ts_rank_cd(Document.search_vector, ts_query)
    rows = session.execute(
        select(
            Document.id,
            Document.filename,
            Document.doc_metadata,
            rank_expr.label("score"),
        )
        .where(Document.search_vector.op("@@")(ts_query), *conditions)
        .order_by(rank_expr.desc(), Document.id.asc())
        .limit(limit)
    ).all()
    if not rows:
        return []
    doc_ids = [row[0] for row in rows]
    chunk_rows = session.execute(
        select(
            DocumentChunk.document_id,
            DocumentChunk.id,
            DocumentChunk.page_no,
            DocumentChunk.chunk_index,
        )
        .where(DocumentChunk.document_id.in_(doc_ids))
        .order_by(DocumentChunk.document_id.asc(), DocumentChunk.chunk_index.asc())
    ).all()
    first_chunk: dict[uuid.UUID, tuple[int, int, int]] = {}
    for chunk_row in chunk_rows:
        chunk_doc_id = uuid.UUID(str(chunk_row[0]))
        if chunk_doc_id not in first_chunk:
            first_chunk[chunk_doc_id] = (
                int(str(chunk_row[1])),
                int(str(chunk_row[2])),
                int(str(chunk_row[3])),
            )
    candidates: list[ChunkCandidate] = []
    for doc_row in rows:
        doc_uuid = uuid.UUID(str(doc_row[0]))
        filename = str(doc_row[1] or "")
        metadata = doc_row[2]
        raw_score = doc_row[3]
        text_value = ""
        if isinstance(metadata, dict) and isinstance(metadata.get("search_text"), str):
            text_value = metadata["search_text"]
        content = text_value or filename
        chunk_id, page_no, chunk_index = first_chunk.get(doc_uuid, (0, 1, 0))
        score_value = (
            float(raw_score)
            if isinstance(raw_score, (int, float))
            else float(str(raw_score or 0))
        )
        candidates.append(
            ChunkCandidate(
                chunk_id=chunk_id,
                document_id=doc_uuid,
                page_no=page_no,
                chunk_index=chunk_index,
                content=content,
                bm25=score_value,
                score=score_value,
            )
        )
    return candidates


def _merge_keyword_candidates(
    chunk_candidates: Sequence[ChunkCandidate],
    canonical_candidates: Sequence[ChunkCandidate],
    *,
    limit: int,
) -> list[ChunkCandidate]:
    matched_docs = {candidate.document_id for candidate in chunk_candidates}
    merged = list(chunk_candidates)
    for candidate in canonical_candidates:
        if candidate.document_id not in matched_docs:
            merged.append(candidate)
    merged.sort(
        key=lambda item: (-float(item.score), item.chunk_id, str(item.document_id))
    )
    return merged[:limit]


def search_keyword(
    session: Session,
    query: str,
    conditions: Sequence[ColumnElement[bool]],
    *,
    limit: int,
) -> tuple[list[ChunkCandidate], str]:
    terms = sanitize_lexical_query(query)
    if not terms:
        return [], "none"
    columns = (
        DocumentChunk.id,
        DocumentChunk.document_id,
        DocumentChunk.page_no,
        DocumentChunk.chunk_index,
        DocumentChunk.content,
    )

    def _rows_to_candidates(rows: Sequence[Any]) -> list[ChunkCandidate]:
        return [
            ChunkCandidate(
                chunk_id=int(row[0]),
                document_id=row[1],
                page_no=int(row[2]),
                chunk_index=int(row[3]),
                content=str(row[4]),
                bm25=float(row[5] or 0.0),
                score=float(row[5] or 0.0),
            )
            for row in rows
        ]

    backend = "none"
    chunk_candidates: list[ChunkCandidate] = []
    try:
        score_expr = func.pdb.score(DocumentChunk.id)
        stmt = (
            select(*columns, score_expr.label("score"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(DocumentChunk.content.op("|||")(terms), *conditions)
            .order_by(score_expr.desc(), DocumentChunk.id.asc())
            .limit(limit)
        )
        with session.begin_nested():
            rows = session.execute(stmt).all()
        chunk_candidates = _rows_to_candidates(rows)
        backend = "bm25"
    except SQLAlchemyError:
        logger.info("ParadeDB BM25 search unavailable; using tsvector fallback")
        try:
            ts_query = func.websearch_to_tsquery("simple", terms)
            rank_expr = func.ts_rank_cd(DocumentChunk.tsv, ts_query)
            stmt = (
                select(*columns, rank_expr.label("score"))
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(DocumentChunk.tsv.op("@@")(ts_query), *conditions)
                .order_by(rank_expr.desc(), DocumentChunk.id.asc())
                .limit(limit)
            )
            rows = session.execute(stmt).all()
            chunk_candidates = _rows_to_candidates(rows)
            backend = "tsvector"
        except SQLAlchemyError:
            logger.exception("tsvector fallback search failed")

    canonical_candidates: list[ChunkCandidate] = []
    try:
        with session.begin_nested():
            canonical_candidates = _canonical_search_candidates(
                session, terms, conditions, limit=limit
            )
    except SQLAlchemyError:
        logger.exception("Canonical document search failed")
    merged = _merge_keyword_candidates(chunk_candidates, canonical_candidates, limit=limit)
    if backend == "none" and canonical_candidates:
        backend = "tsvector"
    return merged, backend


def search_semantic(
    session: Session,
    query_vector: Sequence[float],
    model: str,
    conditions: Sequence[ColumnElement[bool]],
    *,
    limit: int,
    ef_search: int = 64,
) -> list[ChunkCandidate]:
    if not query_vector:
        return []
    with contextlib.suppress(SQLAlchemyError):
        session.execute(text(f"SET LOCAL hnsw.ef_search = {max(1, int(ef_search))}"))
    columns = (
        DocumentChunk.id,
        DocumentChunk.document_id,
        DocumentChunk.page_no,
        DocumentChunk.chunk_index,
        DocumentChunk.content,
    )
    try:
        vector_param = cast(
            bindparam("query_vec", value=_vector_literal(query_vector), type_=String()),
            Vector(len(query_vector)),
        )
        distance_expr = DocumentChunk.embedding.op("<=>")(vector_param)
        score_expr = literal(1.0) - distance_expr
        stmt = (
            select(*columns, score_expr.label("score"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.embedding.is_not(None),
                DocumentChunk.embedding_model == model,
                *conditions,
            )
            .order_by(distance_expr.asc(), DocumentChunk.id.asc())
            .limit(limit)
        )
        rows = session.execute(stmt).all()
        return [
            ChunkCandidate(
                chunk_id=int(row[0]),
                document_id=row[1],
                page_no=int(row[2]),
                chunk_index=int(row[3]),
                content=str(row[4]),
                vector=float(row[5] or 0.0),
                score=float(row[5] or 0.0),
            )
            for row in rows
        ]
    except SQLAlchemyError:
        logger.exception("Semantic search failed")
        return []


def describe_filters(filters: dict[str, Any]) -> dict[str, Any]:
    """Return JSON-safe filter values for export metadata."""
    return {
        key: (str(value) if isinstance(value, uuid.UUID) else value)
        for key, value in filters.items()
    }


__all__ = [
    "ChunkCandidate",
    "apply_cursor",
    "apply_rerank",
    "decode_cursor",
    "decode_rank_cursor",
    "describe_filters",
    "encode_cursor",
    "encode_rank_cursor",
    "group_best_by_document",
    "lexical_backend_available",
    "make_snippet",
    "rrf_fuse",
    "sanitize_lexical_query",
    "search_keyword",
    "search_semantic",
]
