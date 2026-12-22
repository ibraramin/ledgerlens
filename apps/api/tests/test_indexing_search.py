from __future__ import annotations

import math
import uuid
from pathlib import Path

import pytest

from ledgerlens.ai.embeddings import (
    FastEmbedProvider,
    FastEmbedReranker,
    HashEmbeddingProvider,
    LexicalReranker,
)
from ledgerlens.pipeline.indexing import ChunkPage, build_search_text, chunk_page, chunk_pages
from ledgerlens.pipeline.search import (
    ChunkCandidate,
    apply_cursor,
    decode_cursor,
    decode_rank_cursor,
    encode_cursor,
    encode_rank_cursor,
    group_best_by_document,
    make_snippet,
    rrf_fuse,
    sanitize_lexical_query,
)


def test_chunk_page_splits_with_overlap_and_respects_page_boundaries() -> None:
    text = " ".join(f"w{index}" for index in range(10))
    chunks = chunk_page(1, text, max_tokens=4, overlap=1)
    assert [chunk.token_count for chunk in chunks] == [4, 4, 4]
    assert chunks[0].content.split() == ["w0", "w1", "w2", "w3"]
    assert chunks[1].content.split() == ["w3", "w4", "w5", "w6"]
    assert chunks[2].content.split() == ["w6", "w7", "w8", "w9"]
    assert [chunk.chunk_index for chunk in chunks] == [0, 1, 2]

    pages = [ChunkPage(2, "page two words here"), ChunkPage(1, "page one words")]
    paged = chunk_pages(pages, max_tokens=400, overlap=60)
    assert [chunk.page_no for chunk in paged] == [1, 2]
    assert [chunk.chunk_index for chunk in paged] == [0, 1]


def test_chunk_page_short_and_empty_pages() -> None:
    assert chunk_page(1, "   \n\n") == []
    short = chunk_page(1, "one two", start_index=5)
    assert len(short) == 1
    assert short[0].chunk_index == 5 and short[0].token_count == 2


def test_build_search_text_includes_canonical_fields_and_line_items() -> None:
    text = build_search_text(
        [
            {
                "invoice_number": "INV-1",
                "supplier_name": "ACME Ltd",
                "currency": "USD",
                "total": 12.5,
                "line_items": [{"description": "Widget", "amount": 10}],
            }
        ],
        filename="invoice.pdf",
    )
    for expected in ("invoice.pdf", "INV-1", "ACME Ltd", "USD", "12.5", "Widget"):
        assert expected in text


def test_hash_embedding_is_deterministic_normalized_and_768d() -> None:
    provider = HashEmbeddingProvider(768)
    first = provider.embed_query("ACME Supplies invoice total 1320")
    second = provider.embed_texts(["ACME Supplies invoice total 1320"])[0]
    assert first == second
    assert len(first) == 768
    assert math.isclose(math.sqrt(sum(value * value for value in first)), 1.0, rel_tol=1e-6)
    unrelated = provider.embed_query("completely unrelated text")
    assert unrelated != first
    assert provider.is_fallback is True


def test_fastembed_provider_when_model_cached() -> None:
    cache_dir = Path.home() / "models" / "ledgerlens" / "fastembed"
    if not cache_dir.is_dir():
        pytest.skip("fastembed cache not present on this host")
    try:
        provider = FastEmbedProvider("google/embeddinggemma-300m", cache_dir, 768, 8)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"fastembed model unavailable: {exc}")
    vectors = provider.embed_texts(["invoice from ACME", "receipt chairs"])
    query = provider.embed_query("ACME invoice")
    assert len(vectors) == 2 and all(len(vector) == 768 for vector in vectors)
    assert len(query) == 768


def test_fastembed_reranker_when_model_cached() -> None:
    cache_dir = Path.home() / "models" / "ledgerlens" / "fastembed"
    if not cache_dir.is_dir():
        pytest.skip("fastembed cache not present on this host")
    try:
        reranker = FastEmbedReranker("BAAI/bge-reranker-base", cache_dir)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"reranker unavailable: {exc}")
    scores = reranker.score("invoice total", ["invoice total due 1320", "unrelated chairs"])
    assert len(scores) == 2
    assert scores[0] > scores[1]


def test_lexical_reranker_and_snippet() -> None:
    reranker = LexicalReranker()
    scores = reranker.score("acme widget", ["ACME Widget invoice", "unrelated"])
    assert scores == [1.0, 0.0]
    snippet = make_snippet("prefix " * 50 + "ACME Widget total" + " suffix" * 50, "widget")
    assert "ACME Widget" in snippet
    assert len(snippet) <= 262


def test_sanitize_lexical_query_strips_dangerous_syntax() -> None:
    assert sanitize_lexical_query('ACME: "unterminated OR (') == "ACME unterminated OR"
    assert sanitize_lexical_query("!!! ...") == ""
    assert "INV-2026-0042" in sanitize_lexical_query("ACME INV-2026-0042")


def _candidate(doc: uuid.UUID, chunk_id: int, score: float, leg: str) -> ChunkCandidate:
    kwargs = {leg: score, "score": score}
    return ChunkCandidate(
        chunk_id=chunk_id,
        document_id=doc,
        page_no=1,
        chunk_index=0,
        content=f"chunk {chunk_id}",
        **kwargs,
    )


def test_group_best_by_document_and_rrf_ordering() -> None:
    doc_a, doc_b, doc_c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    keyword = group_best_by_document(
        [
            _candidate(doc_a, 1, 5.0, "bm25"),
            _candidate(doc_a, 2, 3.0, "bm25"),
            _candidate(doc_b, 3, 4.0, "bm25"),
        ],
        "bm25",
    )
    assert [item.document_id for item in keyword] == [doc_a, doc_b]
    assert keyword[0].chunk_id == 1

    semantic = group_best_by_document(
        [
            _candidate(doc_b, 4, 0.9, "vector"),
            _candidate(doc_c, 5, 0.8, "vector"),
        ],
        "vector",
    )
    fused = rrf_fuse(keyword, semantic, k=60)
    assert [item.document_id for item in fused] == [doc_b, doc_a, doc_c]
    assert fused[0].rrf == pytest.approx(1 / 62 + 1 / 61)
    assert fused[0].bm25 == 4.0 and fused[0].vector == 0.9
    assert fused[1].vector is None and fused[2].bm25 is None
    assert fused[0].score == pytest.approx(fused[0].rrf or 0)


def test_cursor_roundtrip_and_filtering() -> None:
    doc_a, doc_b, doc_c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    ordered = [
        _candidate(doc_a, 1, 0.9, "bm25"),
        _candidate(doc_b, 2, 0.5, "bm25"),
        _candidate(doc_c, 3, 0.5, "bm25"),
    ]
    # Make document id order deterministic for equal scores.
    ordered = sorted(ordered, key=lambda item: (-item.score, str(item.document_id)))
    cursor = encode_cursor(ordered[0])
    score, doc_id = decode_cursor(cursor)
    assert score == ordered[0].score and doc_id == str(ordered[0].document_id)
    remaining = apply_cursor(ordered, cursor)
    assert [item.document_id for item in remaining] == [
        item.document_id for item in ordered[1:]
    ]
    with pytest.raises(ValueError):
        decode_cursor("not-a-cursor")


def test_cursor_context_binding_and_rank_cursor() -> None:
    item = _candidate(uuid.uuid4(), 1, 0.5, "bm25")
    score_cursor = encode_cursor(item, context="query-a")
    assert decode_cursor(score_cursor, context="query-a") == (
        item.score,
        str(item.document_id),
    )
    with pytest.raises(ValueError):
        decode_cursor(score_cursor, context="query-b")
    rank_cursor = encode_rank_cursor(25, context="query-a")
    assert decode_rank_cursor(rank_cursor, context="query-a") == 25
    with pytest.raises(ValueError):
        decode_rank_cursor(rank_cursor, context="query-b")
    with pytest.raises(ValueError):
        decode_rank_cursor("bad-cursor")
