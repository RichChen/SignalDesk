"""Crash recovery end to end: a killed worker's run must be finishable by another.

The unit tests show ``recover_stale`` moves rows correctly. This file answers the question
an operator actually asks: if the worker dies mid-investigation, does the incident get
investigated or does it hang forever?

The setup is the honest one — a real ``InvestigationEngine`` and a real queue — with the
"crash" simulated by claiming a run, marking it RUNNING, and abandoning it, which is
exactly the database state a killed process leaves behind.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine
from app.queue import Worker, claim_next, enqueue, recover_stale, run_pending, stats


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "recovery.db")
    seed_demo(database)
    return database


def _engine(db: Database) -> InvestigationEngine:
    # dispatch="queue" so ``start`` does not spawn its own thread and race this test.
    return InvestigationEngine(db, sleeper=lambda _: None, dispatch="queue")


def _new_incident(db: Database, incident_id: str) -> None:
    db.insert_incident(
        {
            "id": incident_id,
            "title": "recovery target",
            "service": "queue-consumer",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "recovery",
            "source": "test",
            "payload": {},
        }
    )


def test_start_enqueues_without_executing_when_dispatch_is_queue(db: Database):
    _new_incident(db, "inc-r1")
    engine = _engine(db)

    run = engine.start("inc-r1")

    assert stats(db)["pending"] == 1
    assert db.get_run(run["id"])["status"] == "QUEUED"


@pytest.mark.parametrize(("incident_id", "expected_status"), [
    ("inc-001", "AWAITING_APPROVAL"),  # Seeded with corroborating telemetry.
    ("inc-r2", "ABSTAINED"),           # An independent alert without measurements.
])
def test_a_killed_worker_leaves_a_recoverable_run(db: Database, incident_id: str, expected_status: str):
    """Simulate: worker claimed the job, set RUNNING, then the process died."""

    if incident_id == "inc-r2":
        _new_incident(db, incident_id)
    engine = _engine(db)
    run = engine.start(incident_id)

    # The worker that dies: claims, flips the run to RUNNING, and never returns.
    job = claim_next(db, worker_id="doomed", lease_seconds=-1)
    assert job.run_id == run["id"]
    db.update_run(run["id"], status="RUNNING", current_step="telemetry")

    # A later worker starts, recovers, and drains.
    recovered = recover_stale(db)
    assert recovered == [run["id"]]

    executed = run_pending(db, engine, worker_name="survivor")

    assert executed == 1
    final = db.get_run(run["id"])
    assert final["status"] == expected_status
    assert final["diagnosis"]
    assert stats(db)["done"] == 1


def test_the_recovered_run_appends_to_the_same_chain(db: Database):
    """Restarting must not rewrite evidence; the chain is append-only."""

    _new_incident(db, "inc-r3")
    engine = _engine(db)
    run = engine.start("inc-r3")
    claim_next(db, worker_id="doomed", lease_seconds=-1)

    # The doomed worker got as far as writing one evidence row.
    from app.investigator import utc_now

    db.add_evidence(
        {
            "incident_id": "inc-r3",
            "run_id": run["id"],
            "source": "telemetry",
            "claim": "written by the worker that died",
            "detail": "partial work",
            "confidence": 0.5,
            "hash": "deadbeef",
            "previous_hash": "GENESIS",
            "created_at": utc_now(),
        }
    )
    recover_stale(db)
    run_pending(db, engine, worker_name="survivor")

    evidence = db.list_evidence("inc-r3", run["id"])
    # The abandoned row is still there: recovery must never delete evidence.
    assert any(row["hash"] == "deadbeef" for row in evidence)
    assert len(evidence) > 1


def test_recovery_does_not_run_a_healthy_lease(db: Database):
    _new_incident(db, "inc-r4")
    engine = _engine(db)
    run = engine.start("inc-r4")
    claim_next(db, worker_id="alive", lease_seconds=600)

    assert recover_stale(db) == []

    # The live worker is still the owner, so a second worker finds nothing to do.
    assert Worker(db, engine, name="other").run_once() is None
    assert db.get_run(run["id"])["status"] == "QUEUED"


def test_two_workers_never_run_the_same_job(db: Database):
    _new_incident(db, "inc-r5")
    engine = _engine(db)
    run = engine.start("inc-r5")

    first = Worker(db, engine, name="w1").run_once()
    second = Worker(db, engine, name="w2").run_once()

    assert first is not None and first.run_id == run["id"]
    assert second is None
    # Exactly one evidence chain, not two interleaved ones.
    assert len(db.list_runs("inc-r5")) == 1


def test_an_exhausted_run_does_not_wedge_the_incident(db: Database):
    """A dead-lettered run must not keep the one-active-run guard armed forever."""

    _new_incident(db, "inc-r6")
    engine = _engine(db)
    run = engine.start("inc-r6")

    claim_next(db, worker_id="doomed", lease_seconds=-1, max_attempts=1)
    db.update_run(run["id"], status="RUNNING", current_step="telemetry")
    recover_stale(db, max_attempts=1)

    assert db.get_run(run["id"])["status"] == "FAILED"
    # The incident can be investigated again because the failed run is no longer active.
    again = engine.start("inc-r6")
    assert again["id"] != run["id"]
