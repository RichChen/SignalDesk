"""Sandbox/canary execution drills with injected connector failures and stale leases."""

from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import action_executor as ax
from app.db import Database, utc_now
from app.queue import claim_next, enqueue, recover_stale


def _db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "sandbox.db")
    db.insert_incident({
        "id": "inc-sandbox", "title": "sandbox", "service": "demo", "severity": "SEV3",
        "status": "OPEN", "summary": "sandbox", "source": "test", "payload": {},
    })
    return db


def _action(db: Database, *, action_id: str = "act-sandbox", run_id: str | None = None) -> None:
    db.add_action({
        "id": action_id, "incident_id": "inc-sandbox", "run_id": run_id,
        "label": "Schedule follow-up", "description": "bounded sandbox rehearsal",
        "risk": "low", "status": "APPROVED", "created_at": utc_now(),
        "kind": "schedule_followup",
    })
    ax.record_approval(db, action_id=action_id, approver="alice")


def test_sandbox_and_canary_are_approval_gated_and_side_effect_free(tmp_path: Path):
    db = _db(tmp_path)
    _action(db)

    sandbox = ax.execute_action(db, action_id="act-sandbox", executor=ax.SandboxExecutor())
    assert sandbox["result"]["stage"] == "sandbox"
    assert "no infrastructure was contacted" in sandbox["result"]["detail"]
    assert db.get_incident("inc-sandbox")["status"] == "OPEN"

    _action(db, action_id="act-canary")
    canary = ax.execute_action(db, action_id="act-canary", executor=ax.CanaryExecutor())
    assert canary["result"]["stage"] == "canary"
    assert "no infrastructure was contacted" in canary["result"]["detail"]


def test_failed_sandbox_attempt_can_retry_and_is_replayable(tmp_path: Path):
    db = _db(tmp_path)
    _action(db, action_id="act-retry")

    class Flaky(ax.SandboxExecutor):
        name = "flaky-sandbox"

        def execute(self, action, spec):
            raise RuntimeError("injected sandbox timeout")

    with pytest.raises(RuntimeError, match="sandbox timeout"):
        ax.execute_action(db, action_id="act-retry", executor=Flaky())

    retried = ax.execute_action(db, action_id="act-retry", executor=ax.SandboxExecutor())
    replay = ax.execute_action(db, action_id="act-retry", executor=ax.SandboxExecutor())
    assert retried["state"] == "EXECUTED"
    assert retried["attempt"] == 2
    assert replay["replayed"] is True
    with db._lock, db.connect() as conn:
        attempts = [dict(row) for row in conn.execute(
            "SELECT state, attempt FROM action_execution_attempts WHERE action_id=? ORDER BY attempt",
            ("act-retry",),
        ).fetchall()]
    assert attempts == [{"state": "FAILED", "attempt": 1}, {"state": "EXECUTED", "attempt": 2}]


def test_old_run_version_and_expired_lease_cannot_submit(tmp_path: Path):
    db = _db(tmp_path)
    db.create_run({"id": "run-sandbox", "incident_id": "inc-sandbox", "status": "RUNNING", "current_step": "triage", "started_at": utc_now()})
    enqueue(db, run_id="run-sandbox", incident_id="inc-sandbox")
    old = claim_next(db, worker_id="old", lease_seconds=-1)
    recover_stale(db, now="2999-01-01T00:00:00Z")
    fresh = claim_next(db, worker_id="fresh", lease_seconds=60, now="2999-01-01T00:00:00Z")
    _action(db, action_id="act-stale", run_id="run-sandbox")

    with pytest.raises(ax.ActionRefused, match="stale run version"):
        ax.execute_action(
            db, action_id="act-stale", executor=ax.SandboxExecutor(),
            run_id="run-sandbox", run_version=1,
            worker_id="fresh", lease_token=fresh.lease_token,
        )
    with pytest.raises(ax.ActionRefused, match="stale lease"):
        ax.execute_action(
            db, action_id="act-stale", executor=ax.SandboxExecutor(),
            run_id="run-sandbox", run_version=2,
            worker_id=old.worker_id, lease_token=old.lease_token,
        )
    assert ax.get_execution(db, "act-stale") is None

