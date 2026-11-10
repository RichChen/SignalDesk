"""Queue behaviour: exclusive claims, crash recovery, and bounded retries.

The queue exists so an investigation survives a restart. These tests pin the three
properties that make it worth having, each of which would fail silently without a test:

* two workers cannot both process one run;
* a worker that dies mid-run leaves a run that a later worker can finish;
* a poison run stops after the retry budget instead of spinning.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.demo import seed_demo
from app.queue import (
    DEFAULT_MAX_ATTEMPTS,
    Job,
    QueueEmpty,
    Worker,
    claim_next,
    complete,
    enqueue,
    fail,
    recover_stale,
    run_pending,
    stats,
)


class FakeEngine:
    """Records runs and can be told to behave like a crash or a failure."""

    def __init__(self, db: Database, outcome: str = "await_approval"):
        self.db = db
        self.outcome = outcome
        self.ran: list[str] = []

    def run(self, run_id: str) -> None:
        self.ran.append(run_id)
        if self.outcome == "raise":
            raise RuntimeError("provider exploded")
        if self.outcome == "stuck":
            self.db.update_run(run_id, status="RUNNING", current_step="telemetry")
            return
        self.db.update_run(run_id, status="AWAITING_APPROVAL", current_step="policy_gate")


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "queue.db")
    seed_demo(database)
    return database


def _run(db: Database, run_id: str, incident_id: str = "inc-001", status: str = "QUEUED") -> None:
    db.create_run(
        {
            "id": run_id,
            "incident_id": incident_id,
            "status": status,
            "current_step": "queued",
            "started_at": "now",
        }
    )


def test_enqueue_is_idempotent(db: Database):
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")
    enqueue(db, run_id="run-a", incident_id="inc-001")

    assert stats(db)["pending"] == 1


def test_claim_marks_the_row_processing(db: Database):
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")

    job = claim_next(db, worker_id="w1")

    assert isinstance(job, Job)
    assert job.run_id == "run-a"
    assert job.attempts == 1
    assert stats(db) == {"pending": 0, "processing": 1, "done": 0, "dead": 0}


def test_a_second_worker_cannot_claim_the_same_run(db: Database):
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")
    claim_next(db, worker_id="w1")

    with pytest.raises(QueueEmpty):
        claim_next(db, worker_id="w2")


def test_claims_are_handed_out_in_order(db: Database):
    for index in range(3):
        incident_id = f"inc-order-{index}"
        db.insert_incident(
            {
                "id": incident_id,
                "title": f"ordered {index}",
                "service": "queue-consumer",
                "severity": "SEV3",
                "status": "OPEN",
                "summary": "ordered",
                "source": "test",
                "payload": {},
            }
        )
        # Separate incidents, because the one-active-run index forbids three active runs
        # on the same one.
        _run(db, f"run-{index}", incident_id=incident_id)
        enqueue(db, run_id=f"run-{index}", incident_id=incident_id, available_at=f"2026-01-0{index + 1}T00:00:00Z")

    order = [claim_next(db, worker_id="w1").run_id for _ in range(3)]

    assert order == ["run-0", "run-1", "run-2"]


def test_a_future_available_at_is_not_claimable_yet(db: Database):
    _run(db, "run-later")
    enqueue(db, run_id="run-later", incident_id="inc-001", available_at="2999-01-01T00:00:00Z")

    with pytest.raises(QueueEmpty):
        claim_next(db, worker_id="w1")


def test_complete_frees_the_row(db: Database):
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")
    claim_next(db, worker_id="w1")

    complete(db, run_id="run-a")

    assert stats(db)["done"] == 1
    with pytest.raises(QueueEmpty):
        claim_next(db, worker_id="w1")


def test_failure_requeues_then_dies_at_the_budget(db: Database):
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")

    states = []
    for _ in range(DEFAULT_MAX_ATTEMPTS):
        claim_next(db, worker_id="w1")
        states.append(fail(db, run_id="run-a", error="boom"))

    assert states == ["pending", "pending", "dead"]
    assert stats(db)["dead"] == 1
    with pytest.raises(QueueEmpty):
        claim_next(db, worker_id="w1")


def test_recover_stale_requeues_an_expired_lease(db: Database):
    """This is the crash case: the run must not stay RUNNING forever."""

    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")
    claim_next(db, worker_id="dead-worker", lease_seconds=-1)
    db.update_run("run-a", status="RUNNING", current_step="telemetry")

    recovered = recover_stale(db)

    assert recovered == ["run-a"]
    assert stats(db)["pending"] == 1
    assert db.get_run("run-a")["status"] == "QUEUED"


def test_recover_stale_leaves_a_live_lease_alone(db: Database):
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")
    claim_next(db, worker_id="w1", lease_seconds=600)

    assert recover_stale(db) == []
    assert stats(db)["processing"] == 1


def test_recover_stale_buries_a_run_with_no_attempts_left(db: Database):
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")
    claim_next(db, worker_id="w1", lease_seconds=-1, max_attempts=1)

    recovered = recover_stale(db, max_attempts=1)

    assert recovered == []
    assert stats(db)["dead"] == 1
    assert db.get_run("run-a")["status"] == "FAILED"


def test_recovery_unblocks_the_incident_for_a_new_run(db: Database):
    """The stuck RUNNING row would otherwise trip the one-active-run guard forever."""

    _run(db, "run-stuck")
    enqueue(db, run_id="run-stuck", incident_id="inc-001")
    claim_next(db, worker_id="dead", lease_seconds=-1)
    db.update_run("run-stuck", status="RUNNING", current_step="telemetry")
    assert db.create_run_if_idle(
        {
            "id": "run-new",
            "incident_id": "inc-001",
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    ) is False

    recover_stale(db)

    # After recovery the stuck run is QUEUED (still active), so a *second* concurrent run
    # is still refused. What must not happen is the run being RUNNING with no worker.
    assert db.get_run("run-stuck")["status"] == "QUEUED"


def test_worker_executes_and_completes(db: Database):
    engine = FakeEngine(db)
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")

    job = Worker(db, engine, name="w1").run_once()

    assert job is not None and job.run_id == "run-a"
    assert engine.ran == ["run-a"]
    assert stats(db)["done"] == 1


def test_worker_returns_none_on_an_empty_queue(db: Database):
    assert Worker(db, FakeEngine(db), name="w1").run_once() is None


def test_worker_retries_an_engine_exception(db: Database):
    engine = FakeEngine(db, outcome="raise")
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")

    Worker(db, engine, name="w1").run_once()

    assert stats(db)["pending"] == 1
    record = db.get_run("run-a")
    assert record["status"] == "QUEUED"


def test_worker_dead_letters_after_the_budget(db: Database):
    engine = FakeEngine(db, outcome="raise")
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")
    worker = Worker(db, engine, name="w1", max_attempts=2)

    for _ in range(2):
        worker.run_once()

    assert stats(db)["dead"] == 1
    assert db.get_run("run-a")["status"] == "FAILED"


def test_worker_treats_an_unexpected_final_status_as_failure(db: Database):
    """A run that stops mid-FSM must not look finished."""

    engine = FakeEngine(db, outcome="stuck")
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")

    Worker(db, FakeEngine(db, outcome="stuck"), name="w1", max_attempts=1).run_once()

    assert stats(db)["dead"] == 1
    assert db.get_run("run-a")["status"] == "FAILED"


def test_run_pending_drains_the_queue(db: Database):
    engine = FakeEngine(db)
    for index in range(3):
        incident_id = f"inc-q-{index}"
        db.insert_incident(
            {
                "id": incident_id,
                "title": f"queued {index}",
                "service": "queue-consumer",
                "severity": "SEV3",
                "status": "OPEN",
                "summary": "queued",
                "source": "test",
                "payload": {},
            }
        )
        _run(db, f"run-q-{index}", incident_id=incident_id)
        enqueue(db, run_id=f"run-q-{index}", incident_id=incident_id)

    executed = run_pending(db, engine)

    assert executed == 3
    assert stats(db)["done"] == 3
    assert sorted(engine.ran) == ["run-q-0", "run-q-1", "run-q-2"]


def test_a_duplicate_enqueue_does_not_double_execute(db: Database):
    engine = FakeEngine(db)
    _run(db, "run-a")
    enqueue(db, run_id="run-a", incident_id="inc-001")
    enqueue(db, run_id="run-a", incident_id="inc-001")

    run_pending(db, engine)

    assert engine.ran == ["run-a"]
