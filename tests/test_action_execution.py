"""Action execution: the closed loop, and the four rules that keep it honest.

Before this, approving an action recorded an intent and nothing else, so the evidence chain
fed a recommendation nobody acted on. Executing that recommendation introduces the first real
side-effect surface in the product, which is why each guard below has a test that would fail
without it:

* an unknown action kind is refused, not attempted;
* a high-risk action needs two *distinct* approvers;
* execution happens at most once;
* nothing executes before a human decision, and every execution records before/after plus a
  rollback plan;
* a rollback of something that never ran is refused.
"""

import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import action_executor as ax
from app.db import Database
from app.demo import seed_demo


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "actions.db")
    seed_demo(database)
    return database


def _action(db: Database, *, kind: str = "schedule_followup", status: str = "PENDING", action_id: str = "act-1") -> dict:
    action = {
        "id": action_id,
        "incident_id": "inc-001",
        "run_id": None,
        "label": "Do the thing",
        "description": "Do the thing carefully",
        "risk": "low",
        "status": status,
        "created_at": "now",
        "kind": kind,
    }
    db.add_action(action)
    return db.get_action(action_id)


def test_an_unknown_kind_is_refused_with_a_reason():
    """The allowlist is the first line of defence: "the model suggested it" is not a reason."""

    db = Database.__new__(Database)  # only spec lookup is needed
    with pytest.raises(ax.ActionRefused) as excinfo:
        ax.spec_for("drop_database")

    assert "not executable" in str(excinfo.value)
    assert "schedule_followup" in str(excinfo.value)


def test_nothing_executes_before_a_human_decision(db: Database):
    _action(db, status="PENDING")
    ax.record_approval(db, action_id="act-1", approver="alice")

    with pytest.raises(ax.ActionRefused) as excinfo:
        ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    assert "not APPROVED" in str(excinfo.value)
    assert ax.get_execution(db, "act-1") is None


def test_a_low_risk_action_runs_with_one_approval(db: Database):
    _action(db, kind="schedule_followup", status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")

    execution = ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    assert execution["state"] == "EXECUTED"
    assert execution["result"]["ok"] is True
    assert db.get_action("act-1")["status"] == "EXECUTED"


def test_a_high_risk_action_needs_two_distinct_approvers(db: Database):
    _action(db, kind="pause_rollout", status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")

    with pytest.raises(ax.ActionRefused) as excinfo:
        ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())
    assert "requires 2" in str(excinfo.value)

    ax.record_approval(db, action_id="act-1", approver="bob")
    execution = ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    assert execution["state"] == "EXECUTED"


def test_one_person_approving_twice_is_still_one_approval(db: Database):
    """Otherwise the two-person rule is one person clicking twice."""

    _action(db, kind="pause_rollout", status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")
    ax.record_approval(db, action_id="act-1", approver="alice")

    assert ax.distinct_approvers(db, "act-1") == ["alice"]
    with pytest.raises(ax.ActionRefused):
        ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())


def test_execution_happens_at_most_once(db: Database):
    _action(db, status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")

    first = ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())
    second = ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    assert second["replayed"] is True
    assert second["started_at"] == first["started_at"]


def test_execution_records_before_after_and_rollback(db: Database):
    _action(db, status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")

    execution = ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    result = execution["result"]
    assert result["before"]["state"] == "unchanged"
    assert result["after"]["state"] == "simulated"
    assert result["rollback"]["plan"], "an action that cannot state its rollback must not run"
    assert result["rollback"]["applied"] is False


def test_a_failing_executor_marks_the_action_failed_and_records_the_error(db: Database):
    class Exploding:
        name = "exploding"

        def execute(self, action, spec):
            raise RuntimeError("connector unreachable")

        def rollback(self, execution):  # pragma: no cover - not reached
            raise AssertionError

    _action(db, status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")

    with pytest.raises(RuntimeError):
        ax.execute_action(db, action_id="act-1", executor=Exploding())

    execution = ax.get_execution(db, "act-1")
    assert execution["state"] == "FAILED"
    assert "connector unreachable" in execution["result"]["error"]
    assert db.get_action("act-1")["status"] == "FAILED"


def test_rollback_undoes_an_executed_action_once(db: Database):
    _action(db, status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")
    ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    rolled = ax.rollback_action(db, action_id="act-1", executor=ax.SimulatedExecutor())
    again = ax.rollback_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    assert rolled["state"] == "ROLLED_BACK"
    assert rolled["result"]["rollback"]["applied"] is True
    assert again["replayed"] is True
    assert db.get_action("act-1")["status"] == "ROLLED_BACK"


def test_concurrent_rollback_claims_the_side_effect_once(db: Database):
    _action(db, status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")
    ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    entered = threading.Event()
    release = threading.Event()

    class BlockingRollback:
        name = "blocking"
        stage = "simulate"
        calls = 0

        def execute(self, action, spec):  # pragma: no cover - execution already happened
            raise AssertionError

        def rollback(self, execution):
            type(self).calls += 1
            entered.set()
            assert release.wait(2)
            return ax.ExecutionResult(ok=True, before={}, after={}, detail="rolled back")

    executor = BlockingRollback()
    first_result = {}

    def first():
        first_result["value"] = ax.rollback_action(db, action_id="act-1", executor=executor)

    thread = threading.Thread(target=first)
    thread.start()
    assert entered.wait(2)
    with pytest.raises(ax.ActionRefused, match="already in progress"):
        ax.rollback_action(db, action_id="act-1", executor=executor)
    release.set()
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert first_result["value"]["state"] == "ROLLED_BACK"
    assert executor.calls == 1


def test_rollback_of_something_that_never_ran_is_refused(db: Database):
    """A rollback record for a non-event would be a false audit trail."""

    _action(db, status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")

    with pytest.raises(ax.ActionRefused) as excinfo:
        ax.rollback_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    assert "never executed" in str(excinfo.value)


def test_executability_explains_what_is_missing(db: Database):
    """The dashboard needs to show "needs one more approval", not surprise the operator."""

    action = _action(db, kind="pause_rollout", status="APPROVED")
    pending = ax.executability(db, action)

    assert pending["executable"] is False
    assert "2 more approval" in pending["reason"]
    assert pending["required"] == 2

    ax.record_approval(db, action_id="act-1", approver="alice")
    one = ax.executability(db, db.get_action("act-1"))
    assert one["executable"] is False
    assert "1 more approval" in one["reason"]

    ax.record_approval(db, action_id="act-1", approver="bob")

    ready = ax.executability(db, db.get_action("act-1"))
    assert ready["executable"] is True
    assert ready["approvers"] == ["alice", "bob"]


def test_executability_says_why_an_unknown_kind_cannot_run(db: Database):
    action = _action(db, kind="unknown", status="APPROVED")
    report = ax.executability(db, action)

    assert report["executable"] is False
    assert "not executable" in report["reason"]


def test_the_simulated_executor_touches_nothing(db: Database):
    """The claim the default mode makes, asserted rather than trusted."""

    _action(db, status="APPROVED")
    ax.record_approval(db, action_id="act-1", approver="alice")
    before = db.get_incident("inc-001")

    execution = ax.execute_action(db, action_id="act-1", executor=ax.SimulatedExecutor())

    assert "no infrastructure was contacted" in execution["result"]["detail"]
    assert db.get_incident("inc-001") == before


def test_decide_action_and_update_action_status_are_different_operations(db: Database):
    """Execution must not overwrite the human decision timestamp with an execution time."""

    _action(db, status="PENDING")
    decided = db.decide_action("act-1", "APPROVED")
    assert decided["decided_at"]

    db.update_action_status("act-1", "EXECUTED")
    after = db.get_action("act-1")

    assert after["status"] == "EXECUTED"
    assert after["decided_at"] == decided["decided_at"]
