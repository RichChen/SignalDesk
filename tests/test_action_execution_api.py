"""Action execution through the API: off, simulate, two-person, and rollback.

The unit tests prove the executor's rules. These prove the endpoint wiring, which is where a
correct mechanism goes unused: an approve path that never calls the executor looks exactly like
one that does until somebody checks for the execution row.
"""

from __future__ import annotations

import contextlib
import dataclasses
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fastapi = pytest.importorskip("fastapi")

from app import action_executor as ax  # noqa: E402
from app import main as app_main  # noqa: E402
from app import tenancy  # noqa: E402


@contextlib.contextmanager
def execution_mode(mode: str):
    original = app_main.settings
    app_main.settings = dataclasses.replace(original, action_execution_mode=mode)
    try:
        yield
    finally:
        app_main.settings = original


def _fixture(action_kind: str = "schedule_followup") -> str:
    """An approved-able action on a fresh incident, owned by the default tenant."""

    db = app_main.db
    suffix = uuid.uuid4().hex[:8]
    incident_id = f"inc-exec-{suffix}"
    db.insert_incident(
        {
            "id": incident_id,
            "title": "execution fixture",
            "service": "queue-consumer",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "execution fixture",
            "source": "test",
            "payload": {},
            "tenant_id": "ten-default",
        }
    )
    action_id = f"act-exec-{suffix}"
    db.add_action(
        {
            "id": action_id,
            "incident_id": incident_id,
            "run_id": None,
            "label": "Do the thing",
            "description": "Do the thing carefully",
            "risk": "low" if action_kind != "pause_rollout" else "high",
            "status": "PENDING",
            "created_at": "now",
            "kind": action_kind,
        }
    )
    return action_id


def test_off_mode_records_the_approval_and_runs_nothing():
    action_id = _fixture()

    with execution_mode("off"):
        result = app_main.approve_action(action_id, principal=None)

    assert result["status"] == "APPROVED"
    assert result["execution"] is None
    assert ax.get_execution(app_main.db, action_id) is None


def test_simulate_mode_executes_on_approval():
    action_id = _fixture()

    with execution_mode("simulate"):
        result = app_main.approve_action(action_id, principal=None)

    assert result["status"] == "EXECUTED"
    assert result["execution"]["state"] == "EXECUTED"
    assert result["execution"]["result"]["rollback"]["plan"]


def test_a_high_risk_action_defers_until_a_second_approver():
    """The endpoint must report the deferral, not silently do nothing."""

    action_id = _fixture("pause_rollout")

    with execution_mode("simulate"):
        first = app_main.approve_action(action_id, principal=None)

    assert first["status"] == "APPROVED"
    assert first["execution"] is None
    assert "more approval" in first["deferred"]
    assert ax.get_execution(app_main.db, action_id) is None


def test_two_distinct_keys_can_satisfy_the_two_person_rule():
    """Two operators in the same tenant is the realistic case for a high-risk action."""

    action_id = _fixture("pause_rollout")
    db = app_main.db
    if tenancy.get_tenant(db, "ten-default") is None:
        tenancy.create_tenant(db, name="default", tenant_id="ten-default")
    principals = [
        tenancy.authenticate(db, tenancy.issue_key(db, tenant_id="ten-default", role="operator"))
        for _ in range(2)
    ]

    with execution_mode("simulate"):
        # Approvals are keyed by credential id, so two different operators count as two.
        ax.record_approval(db, action_id=action_id, approver=principals[0].key_id)
        ax.record_approval(db, action_id=action_id, approver=principals[1].key_id)
        result = app_main.approve_action(action_id, principal=principals[0])

    assert result["execution"]["state"] == "EXECUTED"


def test_rollback_endpoint_undoes_an_execution():
    action_id = _fixture()

    with execution_mode("simulate"):
        app_main.approve_action(action_id, principal=None)
        rolled = app_main.rollback_action_endpoint(action_id, principal=None)

    assert rolled["state"] == "ROLLED_BACK"
    assert rolled["result"]["rollback"]["applied"] is True


def test_rollback_endpoint_refuses_something_that_never_ran():
    action_id = _fixture()

    with pytest.raises(fastapi.HTTPException) as excinfo:
        app_main.rollback_action_endpoint(action_id, principal=None)

    assert excinfo.value.status_code == 409


def test_execute_endpoint_refuses_when_execution_is_disabled():
    action_id = _fixture()

    with execution_mode("off"):
        with pytest.raises(fastapi.HTTPException) as excinfo:
            app_main.execute_action_endpoint(action_id, principal=None)

    assert excinfo.value.status_code == 409


def test_execute_endpoint_is_idempotent():
    action_id = _fixture()

    with execution_mode("simulate"):
        app_main.approve_action(action_id, principal=None)
        again = app_main.execute_action_endpoint(action_id, principal=None)

    assert again["replayed"] is True


def test_rejecting_an_action_never_executes_it():
    action_id = _fixture()

    with execution_mode("simulate"):
        rejected = app_main.reject_action(action_id, principal=None)

    assert rejected["status"] == "REJECTED"
    assert ax.get_execution(app_main.db, action_id) is None
