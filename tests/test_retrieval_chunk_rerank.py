"""Markdown chunking + optional rerank must not alter the default G-01 search path."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database  # noqa: E402
from app.demo import seed_demo  # noqa: E402
from app.retrieval import (  # noqa: E402
    A0RRFKnowledgeRetriever,
    ChunkedHybridRetriever,
    LexicalOverlapReranker,
    chunk_markdown,
)


def test_chunk_markdown_splits_on_headings_and_packs():
    chunks = chunk_markdown(
        "# Alpha\nshort\n\n## Beta\n" + ("word " * 400) + "\n\n## Gamma\nok\n",
        parent_id="doc-1",
        max_chars=200,
    )
    assert chunks[0].heading == "Alpha"
    assert any(chunk.heading.startswith("Beta") for chunk in chunks)
    assert chunks[-1].heading == "Gamma"
    assert all(chunk.parent_id == "doc-1" for chunk in chunks)
    assert all(chunk.id.startswith("doc-1#c") for chunk in chunks)


def test_default_search_identical_with_explicit_none_reranker(tmp_path: Path):
    db = Database(tmp_path / "retr.db")
    seed_demo(db)
    plain = A0RRFKnowledgeRetriever(db).search("dependency timeout", "notification-api", limit=3)
    explicit = A0RRFKnowledgeRetriever(db, reranker=None).search(
        "dependency timeout", "notification-api", limit=3
    )
    assert [row["id"] for row in plain] == [row["id"] for row in explicit]
    assert [row["score"] for row in plain] == [row["score"] for row in explicit]
    assert all("+lexical-overlap" not in row["retrieval_method"] for row in plain)


def test_optional_reranker_changes_method_label(tmp_path: Path):
    db = Database(tmp_path / "retr2.db")
    seed_demo(db)
    results = A0RRFKnowledgeRetriever(db, reranker=LexicalOverlapReranker()).search(
        "dependency timeout after rollout", "notification-api", limit=3
    )
    assert results
    assert results[0]["retrieval_method"].endswith("+lexical-overlap")
    assert "rerank" in results[0]


def test_chunked_hybrid_retriever_returns_parent_citation():
    retriever = ChunkedHybridRetriever(
        [
            {
                "id": "rb-1",
                "service": "checkout",
                "title": "checkout guide",
                "body": "# Noise\nignore\n\n## Timeout handling\nCollect renderer latency before rollback.\n",
            }
        ],
        reranker=LexicalOverlapReranker(),
    )
    results = retriever.search("renderer latency before rollback", "checkout", limit=2)
    assert results
    assert results[0]["citation"]["source_id"] == "rb-1"
    assert "chunk_id" in results[0]["citation"]
