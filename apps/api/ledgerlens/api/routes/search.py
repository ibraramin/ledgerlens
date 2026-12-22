"""Hybrid search endpoint (FR-5): keyword BM25 | semantic pgvector | hybrid RRF."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from ...ai.embeddings import get_embedding_provider, get_reranker
from ...config import get_settings
from ...db import get_db
from ...errors import ApiError
from ...models import Document, InvoiceRecord
from ...pipeline.search import (
    ChunkCandidate,
    apply_cursor,
    apply_rerank,
    decode_rank_cursor,
    encode_cursor,
    encode_rank_cursor,
    group_best_by_document,
    make_snippet,
    rrf_fuse,
    search_keyword,
    search_semantic,
)
from ...pipeline.search_filters import DocumentFilters, document_filter_conditions
from ...schemas import DocumentSummary, SearchItem, SearchResponse, SearchScoreBreakdown
from ..views import summary

router = APIRouter(prefix="/api/v1", tags=["search"])


def _set_leg_score(candidates: list[ChunkCandidate], leg: str) -> list[ChunkCandidate]:
    for item in candidates:
        item.score = float(getattr(item, leg) or 0.0)
    return candidates


def _cursor_context(
    q: str, mode: str, rerank: bool, filters: DocumentFilters
) -> str:
    payload = {
        "q": q,
        "mode": mode,
        "rerank": bool(rerank),
        "filters": asdict(filters),
    }
    raw = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()[:24]


def _summaries_for(
    session: Session, document_ids: list[Any]
) -> dict[Any, DocumentSummary]:
    if not document_ids:
        return {}
    rows = session.execute(
        select(Document, InvoiceRecord)
        .outerjoin(
            InvoiceRecord,
            and_(
                InvoiceRecord.document_id == Document.id,
                InvoiceRecord.record_index == 0,
            ),
        )
        .where(Document.id.in_(document_ids))
    ).all()
    return {doc.id: summary(doc, record) for doc, record in rows}


@router.get(
    "/search",
    response_model=SearchResponse,
    summary="Search documents (keyword, semantic or hybrid RRF)",
)
def search_documents(
    q: Annotated[
        str,
        Query(
            min_length=1,
            max_length=500,
            description="Search query",
            examples=["ACME invoice 2026"],
        ),
    ],
    db: Session = Depends(get_db),
    mode: Annotated[
        Literal["keyword", "semantic", "hybrid"],
        Query(
            description="Retrieval mode: BM25, vector similarity or RRF hybrid",
            examples=["hybrid"],
        ),
    ] = "hybrid",
    rerank: Annotated[
        bool,
        Query(
            description="Cross-encode rerank the top candidates",
            examples=[False],
        ),
    ] = False,
    doc_type: Annotated[str | None, Query()] = None,
    status: Annotated[
        Literal["queued", "processing", "completed", "failed"] | None, Query()
    ] = None,
    needs_review: Annotated[bool | None, Query()] = None,
    supplier: Annotated[str | None, Query()] = None,
    currency: Annotated[str | None, Query()] = None,
    invoice_date_from: Annotated[date | None, Query()] = None,
    invoice_date_to: Annotated[date | None, Query()] = None,
    total_min: Annotated[Decimal | None, Query()] = None,
    total_max: Annotated[Decimal | None, Query()] = None,
    created_from: Annotated[date | None, Query()] = None,
    created_to: Annotated[date | None, Query()] = None,
    batch_id: Annotated[uuid.UUID | None, Query()] = None,
    validation_rule: Annotated[str | None, Query()] = None,
    has_findings: Annotated[bool | None, Query()] = None,
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> SearchResponse:
    settings = get_settings()
    started = time.perf_counter()
    effective_limit = limit or settings.search_default_limit
    if effective_limit > settings.search_max_limit:
        effective_limit = settings.search_max_limit
    filters = DocumentFilters(
        doc_type=doc_type,
        status=status,
        needs_review=needs_review,
        supplier=supplier,
        currency=currency,
        invoice_date_from=invoice_date_from,
        invoice_date_to=invoice_date_to,
        total_min=total_min,
        total_max=total_max,
        created_from=created_from,
        created_to=created_to,
        batch_id=batch_id,
        validation_rule=validation_rule,
        has_findings=has_findings,
    )
    conditions = document_filter_conditions(filters)
    candidate_limit = settings.search_candidate_limit
    degraded = False
    lexical_backend: str | None = None
    keyword_grouped: list[ChunkCandidate] = []
    semantic_grouped: list[ChunkCandidate] = []

    if mode in ("keyword", "hybrid"):
        raw_keyword, lexical_backend = search_keyword(
            db, q, conditions, limit=candidate_limit
        )
        if lexical_backend != "bm25":
            degraded = True
        keyword_grouped = _set_leg_score(
            group_best_by_document(raw_keyword, "bm25"), "bm25"
        )

    if mode in ("semantic", "hybrid"):
        provider = get_embedding_provider(settings)
        if provider.is_fallback:
            degraded = True
        query_vector: list[float] | None = None
        try:
            query_vector = provider.embed_query(q)
        except Exception:  # noqa: BLE001 - semantic leg degrades; keyword results remain
            degraded = True
        if query_vector is not None:
            raw_semantic = search_semantic(
                db,
                query_vector,
                provider.model,
                conditions,
                limit=candidate_limit,
                ef_search=settings.hnsw_ef_search,
            )
            semantic_grouped = _set_leg_score(
                group_best_by_document(raw_semantic, "vector"), "vector"
            )

    if mode == "keyword":
        ranked = keyword_grouped
    elif mode == "semantic":
        ranked = semantic_grouped
    elif mode == "hybrid":
        ranked = rrf_fuse(keyword_grouped, semantic_grouped, k=settings.rrf_k)
    else:  # pragma: no cover - FastAPI Literal validation prevents this
        ranked = []

    reranked = False
    if rerank and ranked:
        reranker = get_reranker(settings)
        if reranker.is_fallback:
            degraded = True
        ranked, reranked = apply_rerank(
            ranked, q, reranker, top_k=settings.reranker_top_k
        )

    total = len(ranked)
    cursor_context = _cursor_context(q, mode, rerank, filters)
    if reranked:
        try:
            start = (
                decode_rank_cursor(cursor, context=cursor_context) if cursor else 0
            )
        except ValueError as exc:
            raise ApiError(422, "INVALID_CURSOR", "The search cursor is invalid") from exc
        page = ranked[start : start + effective_limit]
        next_start = start + len(page)
        next_cursor = (
            encode_rank_cursor(next_start, context=cursor_context)
            if page and next_start < len(ranked)
            else None
        )
    else:
        try:
            remaining = apply_cursor(ranked, cursor, context=cursor_context)
        except ValueError as exc:
            raise ApiError(422, "INVALID_CURSOR", "The search cursor is invalid") from exc
        page = remaining[:effective_limit]
        next_cursor = (
            encode_cursor(page[-1], context=cursor_context)
            if len(remaining) > effective_limit and page
            else None
        )
    summaries = _summaries_for(db, [item.document_id for item in page])
    items: list[SearchItem] = []
    for candidate in page:
        document = summaries.get(candidate.document_id)
        if document is None:
            continue
        items.append(
            SearchItem(
                document_id=candidate.document_id,
                document=document,
                chunk_id=candidate.chunk_id,
                chunk_index=candidate.chunk_index,
                page_no=candidate.page_no,
                snippet=make_snippet(candidate.content, q),
                score=float(candidate.score),
                score_breakdown=SearchScoreBreakdown(
                    bm25=candidate.bm25,
                    vector=candidate.vector,
                    rrf=candidate.rrf,
                    rerank=candidate.rerank,
                ),
            )
        )
    return SearchResponse(
        q=q,
        mode=mode,
        items=items,
        total=total,
        limit=effective_limit,
        next_cursor=next_cursor,
        took_ms=round((time.perf_counter() - started) * 1000, 2),
        reranked=reranked,
        degraded=degraded,
        lexical_backend=lexical_backend,
    )


__all__ = ["router"]
