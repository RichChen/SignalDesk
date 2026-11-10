import hashlib
import json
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


def _evidence_payload(
    *,
    incident_id: str = "inc-review",
    run_id: str = "run-review",
    source: str = "logs",
    claim: str = "latency increased",
    detail: str = "p95=820ms",
    confidence: float = 0.9,
    previous_hash: str = "GENESIS",
    created_at: str = "2026-11-10T00:00:00Z",
    metadata: dict | None = None,
) -> dict:
    """Build the exact payload InvestigationEngine._evidence hashes."""
    payload = {
        "incident_id": incident_id,
        "run_id": run_id,
        "source": source,
        "claim": claim,
        "detail": detail,
        "confidence": confidence,
        "previous_hash": previous_hash,
        "created_at": created_at,
    }
    if metadata:
        payload["metadata"] = dict(metadata)
    return payload


def _insert_evidence(db: Database, **overrides) -> dict:
    payload = _evidence_payload(**overrides)
    if not db.get_run(payload["run_id"]):
        db.create_run({
            "id": payload["run_id"],
            "incident_id": payload["incident_id"],
            "status": "RUNNING",
            "current_step": "synthesis",
            "started_at": "now",
        })
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return db.add_evidence({**payload, "hash": digest})


def test_provenance_exposes_read_only_connector_metadata(tmp_path: Path):
    db = Database(tmp_path / "provenance.db")
    _incident(db)
    record = _insert_evidence(
        db,
        source="metrics",
        claim="p95 latency crossed the SLO",
        detail="rate(http_request_duration_seconds[5m]) = 2.4s",
        confidence=0.8,
        metadata={
            "connector": "prometheus-http",
            "access": "read-only",
            "provider": "prometheus",
            "query": "rate(http_errors_total[5m])",
        },
    )

    result = EvidenceReviewService(db).review("inc-review")
    provenance = result["evidence_provenance"]

    assert len(provenance) == len(result["evidence"]) == 1
    item = provenance[0]
    assert item["evidence_id"] == record["id"]
    assert item["source"] == "metrics"
    assert item["connector"] == "prometheus-http"
    assert item["access"] == "read-only"
    assert item["provider"] == "prometheus"
    assert item["query"] == "rate(http_errors_total[5m])"
    assert item["hash"] == record["hash"]
    assert item["previous_hash"] == "GENESIS"
    assert item["content_hash_valid"] is True
    assert item["chain_link_valid"] is True


def test_provenance_detects_tampered_evidence_per_record(tmp_path: Path):
    db = Database(tmp_path / "provenance-tamper.db")
    _incident(db)
    first = _insert_evidence(db, claim="first signal")
    second = _insert_evidence(
        db, claim="second signal", previous_hash=first["hash"], created_at="2026-11-10T00:00:01Z"
    )
    db.execute("UPDATE evidence SET detail = ? WHERE id = ?", ("tampered detail", second["id"]))

    provenance = EvidenceReviewService(db).review("inc-review")["evidence_provenance"]

    assert [item["content_hash_valid"] for item in provenance] == [True, False]
    # Tampering with detail does not rewrite previous_hash, so the chain still links.
    assert [item["chain_link_valid"] for item in provenance] == [True, True]


def test_provenance_detects_broken_chain_link(tmp_path: Path):
    db = Database(tmp_path / "provenance-chain.db")
    _incident(db)
    _insert_evidence(db, claim="first signal")
    second = _insert_evidence(
        db,
        claim="second signal",
        previous_hash="not-the-first-hash",
        created_at="2026-11-10T00:00:01Z",
    )

    provenance = EvidenceReviewService(db).review("inc-review")["evidence_provenance"]

    assert [item["chain_link_valid"] for item in provenance] == [True, False]
    assert provenance[1]["evidence_id"] == second["id"]
    assert provenance[1]["previous_hash"] == "not-the-first-hash"
    # The record is internally consistent even though it is not linked to the chain.
    assert provenance[1]["content_hash_valid"] is True


def test_provenance_without_metadata_degrades_to_none_and_keeps_order(tmp_path: Path):
    db = Database(tmp_path / "provenance-fixture.db")
    _incident(db)
    first = _insert_evidence(db, source="fixture", claim="demo signal")
    second = _insert_evidence(
        db, source="fixture", claim="demo signal", previous_hash=first["hash"], created_at="2026-11-10T00:00:01Z"
    )

    result = EvidenceReviewService(db).review("inc-review")
    provenance = result["evidence_provenance"]

    assert [item["evidence_id"] for item in provenance] == [first["id"], second["id"]]
    assert [item["evidence_id"] for item in provenance] == [item["id"] for item in result["evidence"]]
    assert [item["connector"] for item in provenance] == [None, None]
    assert [item["access"] for item in provenance] == [None, None]
    assert all(item["content_hash_valid"] for item in provenance)
    assert all(item["chain_link_valid"] for item in provenance)


def test_provenance_tolerates_bad_json_and_non_dict_metadata(tmp_path: Path):
    db = Database(tmp_path / "provenance-bad-metadata.db")
    _incident(db)
    first = _insert_evidence(db, claim="bad json metadata")
    second = _insert_evidence(
        db, claim="non-dict metadata", previous_hash=first["hash"], created_at="2026-11-10T00:00:01Z"
    )
    db.execute("UPDATE evidence SET metadata_json = ? WHERE id = ?", ("{not valid json", first["id"]))
    db.execute("UPDATE evidence SET metadata_json = ? WHERE id = ?", ("[1, 2, 3]", second["id"]))

    result = EvidenceReviewService(db).review("inc-review")
    provenance = result["evidence_provenance"]

    assert len(provenance) == 2
    assert [item["evidence_id"] for item in provenance] == [first["id"], second["id"]]
    assert [item["connector"] for item in provenance] == [None, None]
    # No-metadata records still hash cleanly; bad metadata must never raise.
    assert [item["content_hash_valid"] for item in provenance] == [True, True]
    assert [item["chain_link_valid"] for item in provenance] == [True, True]
    assert [item["metadata"] for item in result["evidence"]] == [{}, {}]
