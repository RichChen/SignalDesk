import sqlite3
from pathlib import Path

import pytest

from app.db import Database
from app.demo import seed_demo
from app.citation_gate import sources_from_evidence, validate_citations
from app.memory import MemoryService
from app.retrieval import A0RRFKnowledgeRetriever


def test_a0_rrf_returns_citations_and_fallback_backend(tmp_path: Path):
    db = Database(tmp_path / "knowledge.db")
    seed_demo(db)
    results = A0RRFKnowledgeRetriever(db).search("dependency timeout after rollout", "notification-api")
    assert results[0]["id"] == "rb-001"
    assert results[0]["retrieval_method"] == "rrf/tfidf-fallback"
    assert results[0]["citation"]["source_id"] == "rb-001"
    assert results[0]["citation"]["version"] == "v4"
    assert results[0]["citation"]["status"] == "active"
    assert results[0]["embedding_provider"]["fallback"] is True
    assert results[0]["embedding_provider"]["dimension"] > 0


def test_superseded_runbook_metadata_survives_db_retriever_gate(tmp_path: Path):
    db = Database(tmp_path / "versioned-knowledge.db")
    db.add_runbook({
        "id": "rb-old", "title": "Old timeout procedure", "service": "payments-api",
        "body": "The superseded procedure flushes DNS.", "tags": ["timeout"],
        "version": "v1", "status": "superseded", "source_type": "runbook",
    })
    result = A0RRFKnowledgeRetriever(db).search("timeout", "payments-api")
    assert result[0]["citation"] == {"source_type": "runbook", "source_id": "rb-old", "version": "v1", "status": "superseded"}

    report = validate_citations([result[0]["id"]], sources_from_evidence([], result))
    assert report["accepted"] == []
    assert report["rejected"] == [{"source_id": "rb-old", "reason": "status_superseded"}]


def test_existing_sqlite_runbook_table_gets_safe_defaults(tmp_path: Path):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE runbooks (id TEXT PRIMARY KEY, title TEXT NOT NULL, service TEXT NOT NULL, body TEXT NOT NULL, tags_json TEXT NOT NULL)")
        conn.execute("INSERT INTO runbooks VALUES (?, ?, ?, ?, ?)", ("legacy", "Legacy", "svc", "body", "[]"))

    books = Database(path).list_runbooks()
    assert books[0]["version"] == "current"
    assert books[0]["status"] == "active"
    assert books[0]["source_type"] == "runbook"


def test_memory_requires_curated_promotion_and_tombstone(tmp_path: Path):
    db = Database(tmp_path / "memory.db")
    service = MemoryService(db)
    record = service.create(content="template-renderer p95 is a leading signal", source_event="inc-001", service="notification-api", confidence=0.9)
    with pytest.raises(ValueError):
        service.transition(record["id"], "active")
    service.transition(record["id"], "verified")
    service.transition(record["id"], "approved")
    service.transition(record["id"], "active")
    service.transition(record["id"], "tombstone")
    stored = db.get_memory(record["id"])
    assert stored["status"] == "tombstone"
    assert stored["tombstoned_at"]

