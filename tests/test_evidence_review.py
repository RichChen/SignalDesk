from pathlib import Path

from app.db import Database
from app.evidence_review import EvidenceReviewService


def _incident(db: Database) -> None:
    db.insert_incident({
        "id": "inc-review", "title": "Review", "service": "search-api",
        "severity": "SEV2", "summary": "latency", "status": "OPEN",
    })


def test_review_aggregates_citation_and_memory_decisions(tmp_path: Path):
    db = Database(tmp_path / "review.db")
    _incident(db)
    db.create_run({"id": "run-review", "incident_id": "inc-review", "status": "RUNNING", "current_step": "synthesis", "started_at": "now"})
    db.add_evidence({
        "incident_id": "inc-review", "run_id": "run-review", "source": "logs",
        "claim": "latency increased", "detail": "p95", "confidence": 0.9,
        "hash": "h1", "previous_hash": "GENESIS", "created_at": "now",
    })
    db.add_timeline("inc-review", "memory_review", "Memory review", {"decision": "selected", "reason": "single_value", "selected_memory_id": "mem-1"}, "run-review")
    db.add_timeline("inc-review", "diagnosis", "Diagnosis", {"citation_gate": {"accepted": ["logs"], "rejected": [{"source_id": "stale", "reason": "status_superseded"}]}}, "run-review")

    result = EvidenceReviewService(db).review("inc-review", "run-review")

    assert result["status"] == "rejected"
    assert result["accepted"] == ["logs", "mem-1"]
    assert result["rejected"] == [{"source_id": "stale", "reason": "status_superseded"}]
    assert result["abstain"] is False
    assert "citation:stale:status_superseded" in result["reasons"]
    assert len(result["evidence"]) == 1


def test_review_abstains_when_memory_review_conflicts(tmp_path: Path):
    db = Database(tmp_path / "review-abstain.db")
    _incident(db)
    db.add_timeline("inc-review", "diagnosis", "Diagnosis", {"citation_gate": {"accepted": ["logs"], "rejected": []}})
    db.add_timeline("inc-review", "memory_review", "Memory review", {"decision": "abstain", "reason": "unresolved_contradiction", "conflict_count": 2})

    result = EvidenceReviewService(db).review("inc-review")

    assert result["status"] == "abstain"
    assert result["abstain"] is True
    assert "memory:unresolved_contradiction" in result["reasons"]
