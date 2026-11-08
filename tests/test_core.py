from pathlib import Path

from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine


def test_investigation_builds_hash_chained_evidence(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    seed_demo(db)
    engine = InvestigationEngine(db, sleeper=lambda _: None)
    run = {"id": "run-test", "incident_id": "inc-001", "status": "QUEUED", "current_step": "queued", "started_at": "now"}
    db.create_run(run)
    engine.run("run-test")
    evidence = db.list_evidence("inc-001", "run-test")
    assert len(evidence) >= 5
    assert evidence[0]["previous_hash"] == "GENESIS"
    for previous, current in zip(evidence, evidence[1:]):
        assert current["previous_hash"] == previous["hash"]
    assert db.get_run("run-test")["status"] == "AWAITING_APPROVAL"
    assert db.list_actions("inc-001")[0]["status"] == "PENDING"
    decisions = db.list_policy_decisions("inc-001", "run-test")
    assert len(decisions) == 1
    assert decisions[0]["chosen_action"] == "telemetry.inspect"
    assert decisions[0]["done"] is False
    assert decisions[0]["observation_ids"]
    engine.decision_logger.close_for_run(
        "run-test", reward=1.0, outcome={"phase": "approval", "human_decision": "approved"}
    )
    closed = db.list_policy_decisions("inc-001", "run-test")[0]
    assert closed["done"] is True
    assert closed["outcome"]["terminal"] is True
    assert closed["outcome"]["human_decision"] == "approved"
    diagnosis = [item for item in db.list_timeline("inc-001", "run-test") if item["kind"] == "diagnosis"][0]
    assert "rb-001" in diagnosis["metadata"]["citations"]
    assert diagnosis["metadata"]["citation_gate"]["rejected"] == []


def test_runbook_retrieval_prefers_matching_service(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    seed_demo(db)
    from app.retrieval import RunbookRetriever
    results = RunbookRetriever(db).search("dependency timeout after rollout", "notification-api")
    assert results[0]["id"] == "rb-001"

