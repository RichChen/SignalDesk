from pathlib import Path

import pytest

from app.db import Database
from app.decision_log import ObservationCandidate, ObservationDecisionLogger, state_hash


def _incident(db: Database) -> None:
    db.insert_incident({
        "id": "inc-decision", "title": "Synthetic alert", "service": "demo",
        "severity": "SEV2", "summary": "queue lag", "source": "test", "payload": {},
    })


def test_decision_contract_is_hashable_and_replayable(tmp_path: Path):
    db = Database(tmp_path / "decision.db")
    _incident(db)
    logger = ObservationDecisionLogger(db)
    state = {"service": "demo", "summary": "queue lag", "step": "telemetry"}
    decision = logger.record(
        incident_id="inc-decision",
        run_id=None,
        state=state,
        candidates=[ObservationCandidate("metrics"), "stop"],
        chosen_action="metrics",
        observation_ids=["metrics-1"],
        latency_ms=2.5,
        token_cost=0,
        reward=0.8,
        done=True,
        outcome={"root_cause": "queue"},
    )

    stored = db.get_policy_decision(decision["id"])
    assert stored is not None
    assert stored["state_hash"] == state_hash(state)
    assert stored["candidate_actions"] == ["metrics", "stop"]
    assert stored["chosen_action"] == "metrics"
    assert stored["done"] is True
    assert stored["outcome"] == {"root_cause": "queue"}


def test_decision_rejects_action_outside_candidate_set(tmp_path: Path):
    db = Database(tmp_path / "decision-invalid.db")
    _incident(db)
    logger = ObservationDecisionLogger(db)
    with pytest.raises(ValueError):
        logger.record(
            incident_id="inc-decision", run_id=None, state={}, candidates=["metrics"], chosen_action="shell"
        )


def test_close_for_run_is_terminal_and_idempotent(tmp_path: Path):
    db = Database(tmp_path / "decision-close.db")
    _incident(db)
    db.create_run({"id": "run-close", "incident_id": "inc-decision", "status": "RUNNING", "current_step": "telemetry", "started_at": "now"})
    logger = ObservationDecisionLogger(db)
    decision = logger.record(
        incident_id="inc-decision",
        run_id="run-close",
        state={"step": "telemetry"},
        candidates=["metrics", "stop"],
        chosen_action="metrics",
        outcome={"phase": "investigation", "terminal": False},
    )

    closed = logger.close_for_run(
        "run-close", reward=1.0, outcome={"phase": "approval", "human_decision": "approved"}
    )
    assert closed[0]["id"] == decision["id"]
    assert closed[0]["done"] is True
    assert closed[0]["reward"] == 1.0
    assert closed[0]["outcome"]["terminal"] is True

    repeated = logger.close_for_run(
        "run-close", reward=0.0, outcome={"phase": "approval", "human_decision": "repeated"}
    )
    assert repeated[0]["reward"] == 1.0
    assert repeated[0]["outcome"]["human_decision"] == "approved"
