"""Approval expiry and reward feedback: the two things that kept the loop from closing.

Before this, two gaps remained after execution landed:

1. **An approval never expired.** An action approved during one incident could be executed
   weeks later against a system that had moved on. That is the exact class of mistake
   approvals exist to prevent.
2. **The reward recorded the approval, not the action's fate.** ``close_for_run`` was called
   with ``reward=1.0`` regardless of whether execution succeeded, failed, was rolled back, or
   never ran. Policy records therefore said "this worked" about things that did not.

The reward formula is a table with a stated basis, not a single number, because a reward whose
derivation is unstated cannot be audited or recomputed.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import action_executor as ax
from app.db import Database
from app.decision_log import ObservationDecisionLogger
from app.demo import seed_demo


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "expiry.db")
    seed_demo(database)
    return database


def _action(db: Database, *, kind: str = "pause_rollout", action_id: str = "act-x") -> dict:
    db.add_action(
        {
            "id": action_id,
            "incident_id": "inc-001",
            "run_id": None,
            "label": "Pause the rollout",
            "description": "pause it",
            "risk": "high",
            "status": "APPROVED",
            "created_at": "now",
            "kind": kind,
        }
    )
    return db.get_action(action_id)


def _age_approval(db: Database, action_id: str, approver: str, seconds: int) -> None:
    """Rewrite the approval timestamp to simulate the passage of time."""

    old = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).replace(microsecond=0)
    stamp = old.isoformat().replace("+00:00", "Z")
    with db._lock, db.connect() as conn:
        conn.execute(
            "UPDATE action_approvals SET created_at = ? WHERE action_id = ? AND approver = ?",
            (stamp, action_id, approver),
        )


# --------------------------------------------------------------------------- expiry


def test_an_approval_reports_when_it_expires(db: Database):
    _action(db)
    approval = ax.record_approval(db, action_id="act-x", approver="alice", ttl_seconds=60)

    assert approval["expires_at"]
    assert not ax.is_expired(approval["created_at"], ttl_seconds=60)


def test_an_old_approval_stops_counting(db: Database):
    """The whole point: a stale approval cannot be used to execute."""

    _action(db)
    ax.record_approval(db, action_id="act-x", approver="alice", ttl_seconds=60)
    ax.record_approval(db, action_id="act-x", approver="bob", ttl_seconds=60)
    _age_approval(db, "act-x", "alice", 3600)

    assert ax.distinct_approvers(db, "act-x") == ["alice", "bob"]  # audit view
    assert ax.distinct_approvers(db, "act-x", ttl_seconds=60) == ["bob"]

    with pytest.raises(ax.ActionRefused) as excinfo:
        ax.execute_action(
            db, action_id="act-x", executor=ax.SimulatedExecutor(), approval_ttl_seconds=60
        )
    assert "outside the 60s window" in str(excinfo.value)


def test_re_approving_refreshes_the_window(db: Database):
    """Otherwise a lapsed approver could never restore their approval."""

    _action(db)
    ax.record_approval(db, action_id="act-x", approver="alice", ttl_seconds=60)
    ax.record_approval(db, action_id="act-x", approver="bob", ttl_seconds=60)
    _age_approval(db, "act-x", "alice", 3600)
    assert ax.distinct_approvers(db, "act-x", ttl_seconds=60) == ["bob"]

    ax.record_approval(db, action_id="act-x", approver="alice", ttl_seconds=60)

    assert set(ax.distinct_approvers(db, "act-x", ttl_seconds=60)) == {"alice", "bob"}


def test_executability_explains_a_lapsed_approval(db: Database):
    """The operator should see "re-approve to restore", not a bare refusal."""

    action = _action(db)
    ax.record_approval(db, action_id="act-x", approver="alice", ttl_seconds=60)
    ax.record_approval(db, action_id="act-x", approver="bob", ttl_seconds=60)
    _age_approval(db, "act-x", "alice", 3600)

    report = ax.executability(db, db.get_action("act-x") or action, ttl_seconds=60)

    assert report["executable"] is False
    assert "re-approve to restore" in report["reason"]
    assert report["expired_approvers"] == ["alice"]
    assert report["approval_ttl_seconds"] == 60


def test_an_unparseable_timestamp_is_treated_as_expired(db: Database):
    """A timestamp that cannot be read cannot be trusted to be fresh."""

    _action(db)
    ax.record_approval(db, action_id="act-x", approver="alice")
    with db._lock, db.connect() as conn:
        conn.execute(
            "UPDATE action_approvals SET created_at = 'not-a-date' WHERE action_id = ?", ("act-x",)
        )

    assert ax.distinct_approvers(db, "act-x", ttl_seconds=60) == []


@pytest.mark.parametrize("ttl", [0, -1])
def test_a_non_positive_window_accepts_nothing(db: Database, ttl: int):
    """``TTL <= 0`` means "do not accept approvals", and fail-closed is the safe reading.

    A zero window whose boundary still counted would let a misconfigured deployment execute
    actions it meant to forbid — the wrong direction for this kind of mistake.
    """

    _action(db)
    ax.record_approval(db, action_id="act-x", approver="alice", ttl_seconds=ttl)

    assert ax.distinct_approvers(db, "act-x", ttl_seconds=ttl) == []

    with pytest.raises(ax.ActionRefused):
        ax.execute_action(
            db, action_id="act-x", executor=ax.SimulatedExecutor(), approval_ttl_seconds=ttl
        )


# --------------------------------------------------------------------------- reward


@pytest.mark.parametrize(
    "decision,execution,expected,basis",
    [
        ("rejected", None, 0.0, "rejected"),
        ("expired", None, 0.0, "expired"),
        ("approved", "executed", 1.0, "executed"),
        ("approved", "rolled_back", 0.1, "rolled_back"),
        ("approved", "failed", 0.05, "execution_failed"),
        ("approved", "deferred", 0.0, "pending_execution"),
        ("approved", "not_requested", 0.6, "approval_only"),
    ],
)
def test_reward_table(decision: str, execution: str | None, expected: float, basis: str):
    reward, actual_basis = ax.terminal_reward(decision=decision, execution=execution)

    assert reward == expected
    assert actual_basis == basis


def test_a_failed_execution_does_not_earn_a_success_reward(db: Database):
    """The defect this replaces: ``reward=1.0`` was hardcoded on the approve path."""

    logger = _one_decision(db)
    reward, basis = ax.terminal_reward(decision="approved", execution="failed")
    closed = logger.close_for_run(
        "run-r", reward=reward, outcome={"execution": "failed", "reward_basis": basis}
    )

    assert closed[0]["reward"] == 0.05
    assert closed[0]["outcome"]["reward_basis"] == "execution_failed"


def test_execution_state_labels_map_to_the_reward_vocabulary():
    assert ax.execution_state_label(None) == "not_requested"
    assert ax.execution_state_label({"state": "EXECUTED"}) == "executed"
    assert ax.execution_state_label({"state": "ROLLED_BACK"}) == "rolled_back"
    assert ax.execution_state_label({"state": "FAILED"}) == "failed"
    assert ax.execution_state_label({"state": "EXECUTING"}) == "deferred"


# --------------------------------------------------------------------------- revision


def _one_decision(db: Database, run_id: str = "run-r") -> ObservationDecisionLogger:
    db.create_run(
        {
            "id": run_id,
            "incident_id": "inc-001",
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )
    logger = ObservationDecisionLogger(db)
    logger.record(
        incident_id="inc-001",
        run_id=run_id,
        state={"step": "telemetry"},
        candidates=["metrics", "stop"],
        chosen_action="metrics",
        outcome={"phase": "investigation", "terminal": False},
    )
    return logger


def test_closing_a_terminal_decision_is_immutable(db: Database):
    """A duplicate approve click must not rewrite a recorded reward."""

    logger = _one_decision(db)
    logger.close_for_run("run-r", reward=1.0, outcome={"reward_basis": "executed"})
    repeated = logger.close_for_run("run-r", reward=0.0, outcome={"reward_basis": "rejected"})

    assert repeated[0]["reward"] == 1.0
    assert repeated[0]["outcome"]["reward_basis"] == "executed"


def test_revision_can_correct_a_terminal_decision_and_names_the_reason(db: Database):
    """A rollback changes the fact, so the reward must be correctable — explicitly."""

    logger = _one_decision(db)
    logger.close_for_run("run-r", reward=1.0, outcome={"reward_basis": "executed"})

    revised = logger.revise_for_run(
        "run-r",
        reward=0.1,
        outcome={"reward_basis": "rolled_back", "execution": "rolled_back"},
        reason="action was rolled back",
    )

    assert revised[0]["reward"] == 0.1
    assert revised[0]["outcome"]["revisions"] == 1
    assert revised[0]["outcome"]["revision_reason"] == "action was rolled back"


def test_repeated_revisions_are_counted(db: Database):
    """A decision that keeps changing is itself a signal worth recording."""

    logger = _one_decision(db)
    logger.close_for_run("run-r", reward=1.0, outcome={"reward_basis": "executed"})
    for _ in range(3):
        revised = logger.revise_for_run(
            "run-r", reward=0.1, outcome={"reward_basis": "rolled_back"}, reason="again"
        )

    assert revised[0]["outcome"]["revisions"] == 3


def test_a_non_terminal_close_can_be_closed_terminally_later(db: Database):
    """The deferral case: the action's fate is unknown, so the decision stays open."""

    logger = _one_decision(db)
    pending = logger.close_for_run(
        "run-r",
        reward=0.0,
        outcome={"reward_basis": "pending_execution", "execution": "deferred"},
        terminal=False,
    )
    assert pending[0]["outcome"]["terminal"] is False

    settled = logger.close_for_run(
        "run-r",
        reward=1.0,
        outcome={"reward_basis": "executed", "execution": "executed"},
    )

    assert settled[0]["reward"] == 1.0
    assert settled[0]["outcome"]["terminal"] is True
