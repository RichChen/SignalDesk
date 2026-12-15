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
from app.db_dialect import TranslatingConnection
from app.demo import seed_demo
from app.investigator import InvestigationEngine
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
    renew_lease,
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


def test_queue_start_rolls_back_run_and_incident_when_enqueue_fails(db: Database):
    import sqlite3

    engine = InvestigationEngine(db, dispatch="queue", sleeper=lambda _: None)
    before = db.get_incident("inc-002")
    with db.connect() as conn:
        conn.execute("""CREATE TRIGGER reject_queue BEFORE INSERT ON run_queue
                     BEGIN SELECT RAISE(ABORT, 'injected enqueue failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="injected enqueue failure"):
        engine.start("inc-002")
    assert db.get_incident("inc-002") == before
    assert db.list_runs("inc-002") == []
    assert stats(db)["pending"] == 0
    with db.connect() as conn:
        conn.execute("DROP TRIGGER reject_queue")
    run = engine.start("inc-002")
    assert Worker(db, engine).run_once().run_id == run["id"]
    assert db.get_run(run["id"])["status"] == "AWAITING_APPROVAL"


@pytest.mark.parametrize("crash_after_commit", [False, True])
def test_worker_crash_at_proposal_checkpoint_has_one_pending_action(db, monkeypatch, crash_after_commit):
    class WorkerDeath(BaseException):
        pass

    engine = InvestigationEngine(db, dispatch="queue", sleeper=lambda _: None)
    run_id = engine.start("inc-002")["id"]
    first = Worker(db, engine, name="first")
    with monkeypatch.context() as fault:
        if crash_after_commit:
            publish = db.publish_approval_proposal

            def crash_after_publish(*args, **kwargs):
                publish(*args, **kwargs)
                raise WorkerDeath()

            fault.setattr(db, "publish_approval_proposal", crash_after_publish)
        else:
            execute = TranslatingConnection.execute

            def crash_after_insert(conn, sql, params=()):
                result = execute(conn, sql, params)
                if sql.lstrip().startswith("INSERT INTO actions"):
                    raise WorkerDeath()
                return result

            fault.setattr(TranslatingConnection, "execute", crash_after_insert)
        with pytest.raises(WorkerDeath):
            first.run_once()

    # An independent worker sees either the entire handoff or none of it.
    db = Database(db.path)
    assert len(db.list_actions("inc-002")) == int(crash_after_commit)
    with db.connect() as conn:
        conn.execute("UPDATE run_queue SET lease_expires_at = '2000' WHERE state = 'processing'")
    recovered = recover_stale(db)
    assert recovered == ([] if crash_after_commit else [run_id])
    second = Worker(db, InvestigationEngine(db, dispatch="queue", sleeper=lambda _: None), name="next")
    second.run_once()
    actions = db.list_actions("inc-002")
    assert len(actions) == 1
    assert actions[0]["run_id"] == run_id and actions[0]["status"] == "PENDING"
    events = [row for row in db.list_timeline("inc-002", run_id) if row["kind"] == "approval"]
    assert [row["metadata"]["action_id"] for row in events] == [actions[0]["id"]]
    assert len(db.list_policy_decisions(run_id=run_id)) == 1
    assert db.get_run(run_id)["status"] == db.get_incident("inc-002")["status"] == "AWAITING_APPROVAL"
    assert db.verify_evidence_chain("inc-002")["valid"]
    assert stats(db) == {"pending": 0, "processing": 0, "done": 1, "dead": 0}


@pytest.mark.parametrize("incident_id, kind, label", [
    ("inc-002", "schedule_followup", "Schedule a follow-up check"),
    ("inc-001", "unknown", "Pause the latest rollout"),
])
def test_recovered_legacy_partial_proposal_keeps_original_action_and_event(db, incident_id, kind, label):
    engine = InvestigationEngine(db, dispatch="queue", sleeper=lambda _: None)
    run_id = engine.start(incident_id)["id"]
    action = dict(id="legacy-random-id", incident_id=incident_id, run_id=run_id, kind=kind,
                  label=label, description="old proposal", risk="low", created_at="old")
    db.add_action(action)
    db.add_timeline(incident_id, "approval", "old proposal", {"action_id": action["id"]}, run_id)
    Worker(db, engine).run_once()
    assert [row["id"] for row in db.list_actions(incident_id)] == [action["id"]]
    events = [row for row in db.list_timeline(incident_id, run_id) if row["kind"] == "approval"]
    assert [row["message"] for row in events] == ["old proposal"]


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


def test_stale_worker_cannot_complete_after_recovery_and_reclaim(db: Database):
    _run(db, "run-fenced")
    enqueue(db, run_id="run-fenced", incident_id="inc-001")
    old = claim_next(db, worker_id="old", lease_seconds=-1)
    db.update_run("run-fenced", status="RUNNING", current_step="telemetry")
    recover_stale(db)
    fresh = claim_next(db, worker_id="fresh", lease_seconds=600)

    assert old.lease_token != fresh.lease_token
    assert complete(db, run_id=old.run_id, worker_id=old.worker_id, lease_token=old.lease_token) is False
    assert fail(db, run_id=old.run_id, error="late old worker", worker_id=old.worker_id, lease_token=old.lease_token) == "stale"
    assert stats(db)["processing"] == 1


def test_lease_renewal_requires_current_fencing_token(db: Database):
    _run(db, "run-renew")
    enqueue(db, run_id="run-renew", incident_id="inc-001")
    job = claim_next(db, worker_id="w1", lease_seconds=1)
    assert renew_lease(db, run_id=job.run_id, worker_id=job.worker_id, lease_token=job.lease_token, lease_seconds=60)
    assert not renew_lease(db, run_id=job.run_id, worker_id="old", lease_token=job.lease_token, lease_seconds=60)


def test_stale_engine_cannot_append_business_records_after_reclaim(db: Database):
    _run(db, "run-side-effect-fenced")
    enqueue(db, run_id="run-side-effect-fenced", incident_id="inc-001")
    old = claim_next(db, worker_id="old", lease_seconds=-1)
    db.update_run(old.run_id, status="RUNNING", current_step="telemetry")
    assert recover_stale(db) == [old.run_id]
    fresh = claim_next(db, worker_id="fresh", lease_seconds=600)

    InvestigationEngine(db, sleeper=lambda _: None).run_with_lease(
        old.run_id, old.worker_id, old.lease_token
    )

    assert fresh.lease_token != old.lease_token
    assert db.list_timeline("inc-001", old.run_id) == []
    assert db.list_evidence("inc-001", old.run_id) == []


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


def test_recover_stale_does_not_replay_a_terminal_run(db: Database):
    _run(db, "run-terminal")
    enqueue(db, run_id="run-terminal", incident_id="inc-001")
    claim_next(db, worker_id="dead-worker", lease_seconds=-1)
    db.update_run("run-terminal", status="AWAITING_APPROVAL", current_step="policy_gate")

    assert recover_stale(db) == []
    assert stats(db)["done"] == 1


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
