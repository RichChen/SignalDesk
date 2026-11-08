from pathlib import Path

from app.db import Database
from app.demo import seed_demo
from app.multiagent import MultiSpecialistService


def test_specialists_produce_auditable_verified_evidence(tmp_path: Path):
    db = Database(tmp_path / "multiagent.db")
    seed_demo(db)
    result = MultiSpecialistService(db).run("inc-001")
    assert result["coverage"] == 0.75
    assert result["unsupported_claim_rate"] == 0.25
    assert result["root_cause_hit"] == 1.0
    assert result["failure_propagation"] == 0
    assert len(db.list_evidence("inc-001", result["run_id"])) == 4
    assert db.get_run(result["run_id"])["status"] == "COMPLETED"


def test_service_marks_missing_agent_policy_as_unsupported(tmp_path: Path):
    db = Database(tmp_path / "multiagent.db")
    seed_demo(db)
    result = MultiSpecialistService(db).run("inc-002")
    assert result["coverage"] == 0.75
    assert result["unsupported_claim_rate"] == 0.25

