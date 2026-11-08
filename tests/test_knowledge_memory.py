from pathlib import Path

import pytest

from app.db import Database
from app.demo import seed_demo
from app.memory import MemoryService
from app.retrieval import A0RRFKnowledgeRetriever


def test_a0_rrf_returns_citations_and_fallback_backend(tmp_path: Path):
    db = Database(tmp_path / "knowledge.db")
    seed_demo(db)
    results = A0RRFKnowledgeRetriever(db).search("dependency timeout after rollout", "notification-api")
    assert results[0]["id"] == "rb-001"
    assert results[0]["retrieval_method"] == "rrf/tfidf-fallback"
    assert results[0]["citation"]["source_id"] == "rb-001"
    assert results[0]["embedding_provider"]["fallback"] is True
    assert results[0]["embedding_provider"]["dimension"] > 0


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

