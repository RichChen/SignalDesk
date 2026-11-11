from pathlib import Path

import pytest

try:
    from fastapi import HTTPException
    from app import main
    from app.main import MemoryAssessmentIn
except ModuleNotFoundError:
    HTTPException = Exception
    main = None
    MemoryAssessmentIn = None

from app.db import Database
from app.evidence_review import EvidenceReviewService
from app.memory import MemoryService

HAS_FASTAPI = main is not None


def _incident(db: Database, incident_id: str = "inc-contract") -> None:
    db.insert_incident(
        {
            "id": incident_id,
            "title": "Contract test",
            "service": "search-api",
            "severity": "SEV2",
            "summary": "latency",
            "status": "OPEN",
        }
    )


@pytest.mark.skipif(not HAS_FASTAPI, reason="FastAPI is optional in the minimal test environment")
def test_assess_memories_contract_returns_decision_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = Database(tmp_path / "memories.db")
    service = MemoryService(db)
    record = service.create(
        content="owner=platform",
        source_event="incident-1",
        service="search-api",
        effective_at="2026-01-01T00:00:00Z",
        confidence=0.9,
    )
    service.transition(record["id"], "verified")
    service.transition(record["id"], "approved")
    service.transition(record["id"], "active")
    monkeypatch.setattr(main, "memories", service)

    result = main.assess_memories(MemoryAssessmentIn(key="search-api"))

    assert set(result) == {"decision", "reason", "selected", "conflicts"}
    assert result["decision"] == "selected"
    assert result["reason"] == "single_value"
    assert result["selected"]["id"] == record["id"]
    assert result["conflicts"] == []


@pytest.mark.skipif(not HAS_FASTAPI, reason="FastAPI is optional in the minimal test environment")
def test_assess_memories_contract_maps_service_validation_to_400(monkeypatch: pytest.MonkeyPatch):
    class BrokenMemoryService:
        def assess_key(self, **kwargs):
            raise ValueError("invalid assessment")

    monkeypatch.setattr(main, "memories", BrokenMemoryService())

    with pytest.raises(HTTPException) as exc_info:
        main.assess_memories(MemoryAssessmentIn(key="search-api"))

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "invalid assessment"


@pytest.mark.skipif(not HAS_FASTAPI, reason="FastAPI is optional in the minimal test environment")
def test_evidence_review_contract_returns_projection_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = Database(tmp_path / "evidence.db")
    _incident(db)
    db.add_timeline(
        "inc-contract",
        "diagnosis",
        "Diagnosis",
        {"citation_gate": {"accepted": ["logs"], "rejected": []}},
    )
    db.add_timeline(
        "inc-contract",
        "memory_review",
        "Memory review",
        {"decision": "selected", "reason": "single_value", "selected_memory_id": "mem-1"},
    )
    monkeypatch.setattr(main, "db", db)
    monkeypatch.setattr(main, "evidence_reviews", EvidenceReviewService(db))

    result = main.review_evidence("inc-contract", principal=None)

    assert set(result) == {
        "incident_id",
        "run_id",
        "status",
        "accepted",
        "rejected",
        "abstain",
        "reasons",
        "citation_gate",
        "memory_review",
        "evidence",
        "evidence_provenance",
        "timeline",
    }
    assert result["incident_id"] == "inc-contract"
    assert isinstance(result["evidence_provenance"], list)
    assert result["status"] == "accepted"
    assert result["abstain"] is False
    assert result["accepted"] == ["logs", "mem-1"]


@pytest.mark.skipif(not HAS_FASTAPI, reason="FastAPI is optional in the minimal test environment")
def test_evidence_review_contract_rejects_unknown_incident_and_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = Database(tmp_path / "evidence-errors.db")
    _incident(db)
    monkeypatch.setattr(main, "db", db)

    with pytest.raises(HTTPException) as missing_incident:
        main.review_evidence("missing", principal=None)
    assert missing_incident.value.status_code == 404
    assert missing_incident.value.detail == "incident not found"

    with pytest.raises(HTTPException) as missing_run:
        main.review_evidence("inc-contract", run_id="missing-run", principal=None)
    assert missing_run.value.status_code == 404
    assert missing_run.value.detail == "run not found"

