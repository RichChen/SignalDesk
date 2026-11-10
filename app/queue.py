"""A durable queue for investigation runs.

Investigations currently start as a daemon thread inside the API process. That works for
one process and loses the work on restart: a run that was mid-flight is left in ``RUNNING``
with nobody to finish it, and no worker can pick it up later.

This queue adds the missing piece — a row per run that survives a restart, a lease so two
workers cannot process the same run, and a retry budget so one poison run cannot spin
forever.

Three properties matter, and each has a test that would fail without it:

1. **A claim is exclusive.** The claim is a compare-and-swap on ``state='pending'``, so a
   second worker that read the same candidate loses the update instead of duplicating the
   work. ``FOR UPDATE SKIP LOCKED`` would be cheaper under heavy contention, but it is
   Postgres-only and a CAS is correct on both engines.
2. **A dead worker's run is recoverable.** A claimed row carries a lease. When the lease
   expires, ``recover_stale`` puts the run back to ``pending`` and resets the run row from
   ``RUNNING`` to ``QUEUED`` so the FSM can start over.
3. **Failure is bounded.** Every claim increments ``attempts``. Past ``max_attempts`` the
   row moves to ``dead`` and the run is marked ``FAILED``, because retrying a poison run
   forever is not resilience.

The queue does not decide whether a run should exist; ``InvestigationEngine.start`` still
does, including the one-active-run guard (G-25). This only decides who executes it.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .db import Database, utc_now

DEFAULT_LEASE_SECONDS = 120
DEFAULT_MAX_ATTEMPTS = 3


class QueueEmpty(Exception):
    """No run is available right now. Not an error; the worker should sleep."""


def _shift(seconds: int) -> str:
    moment = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=seconds)
    return moment.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Job:
    """A claimed run: everything a worker needs to execute it."""

    run_id: str
    incident_id: str
    attempts: int
    worker_id: str


def enqueue(db: Database, *, run_id: str, incident_id: str, available_at: str | None = None) -> None:
    """Make a run claimable. Idempotent so a retried start cannot queue twice."""

    with db._lock, db.connect() as conn:
        conn.execute(
            """INSERT INTO run_queue (run_id,incident_id,state,attempts,available_at,enqueued_at)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT (run_id) DO NOTHING""",
            (run_id, incident_id, "pending", 0, available_at or utc_now(), utc_now()),
        )


def claim_next(
    db: Database,
    *,
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    now: str | None = None,
    attempts: int = 8,
) -> Job:
    """Claim one pending run, or raise ``QueueEmpty``.

    The CAS loop is deliberate: another worker may claim the candidate between the read
    and the update, and that is a normal outcome, not an error.
    """

    clock = now or utc_now()
    for _ in range(attempts):
        with db._lock, db.connect() as conn:
            row = conn.execute(
                """SELECT run_id, incident_id, attempts FROM run_queue
                WHERE state = 'pending' AND available_at <= ?
                ORDER BY available_at, enqueued_at, run_id
                LIMIT 1""",
                (clock,),
            ).fetchone()
            if row is None:
                raise QueueEmpty("no pending run")

            candidate = dict(row)
            if candidate["attempts"] >= max_attempts:
                # Exhausted before it was even claimed: a run whose retries are used up
                # must not be handed out again.
                conn.execute(
                    "UPDATE run_queue SET state = 'dead' WHERE run_id = ? AND state = 'pending'",
                    (candidate["run_id"],),
                )
                continue

            updated = conn.execute(
                """UPDATE run_queue
                SET state = 'processing', worker_id = ?, lease_expires_at = ?,
                    attempts = attempts + 1, claimed_at = ?
                WHERE run_id = ? AND state = 'pending'""",
                (worker_id, _shift(lease_seconds), clock, candidate["run_id"]),
            )
            if updated.rowcount == 1:
                return Job(
                    run_id=candidate["run_id"],
                    incident_id=candidate["incident_id"],
                    attempts=candidate["attempts"] + 1,
                    worker_id=worker_id,
                )
            # Lost the CAS; another worker took it. Look for the next candidate.
    raise QueueEmpty("no run could be claimed")


def complete(db: Database, *, run_id: str) -> None:
    """Mark a run finished. Called after the FSM reaches a terminal state."""

    with db._lock, db.connect() as conn:
        conn.execute(
            """UPDATE run_queue SET state = 'done', lease_expires_at = NULL, completed_at = ?
            WHERE run_id = ?""",
            (utc_now(), run_id),
        )


def fail(
    db: Database,
    *,
    run_id: str,
    error: str,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    retry_after_seconds: int = 0,
) -> str:
    """Record a failure and decide between retry and dead-lettering.

    Returns the resulting state so the caller (and the test) can assert the decision
    instead of inferring it from side effects.
    """

    with db._lock, db.connect() as conn:
        row = conn.execute(
            "SELECT attempts FROM run_queue WHERE run_id = ?", (run_id,)
        ).fetchone()
        attempts = int(dict(row)["attempts"]) if row else max_attempts
        if attempts >= max_attempts:
            conn.execute(
                """UPDATE run_queue SET state = 'dead', last_error = ?, lease_expires_at = NULL
                WHERE run_id = ?""",
                (error[:500], run_id),
            )
            return "dead"
        conn.execute(
            """UPDATE run_queue
            SET state = 'pending', last_error = ?, lease_expires_at = NULL,
                worker_id = NULL, available_at = ?
            WHERE run_id = ?""",
            (error[:500], _shift(retry_after_seconds), run_id),
        )
        return "pending"


def recover_stale(
    db: Database,
    *,
    now: str | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> list[str]:
    """Requeue runs whose worker died, and reconcile the run rows.

    A crashed worker leaves two inconsistent things: a ``processing`` queue row whose lease
    expired, and a run row stuck in ``RUNNING``. Both have to be reset, otherwise the one
    active-run guard (G-25) blocks every later investigation of that incident forever.

    Returns the run ids that were requeued, so a caller can log or assert them.
    """

    clock = now or utc_now()
    requeued: list[str] = []
    with db._lock, db.connect() as conn:
        rows = conn.execute(
            """SELECT run_id, attempts FROM run_queue
            WHERE state = 'processing' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?""",
            (clock,),
        ).fetchall()

        for raw in rows:
            record = dict(raw)
            run_id = record["run_id"]
            if int(record["attempts"]) >= max_attempts:
                conn.execute(
                    """UPDATE run_queue SET state = 'dead', lease_expires_at = NULL,
                    last_error = ? WHERE run_id = ?""",
                    ("lease expired with no attempts left", run_id),
                )
                conn.execute(
                    "UPDATE runs SET status = 'FAILED', error = ?, finished_at = ? WHERE id = ?",
                    ("worker lease expired", clock, run_id),
                )
                continue

            claimed = conn.execute(
                """UPDATE run_queue
                SET state = 'pending', worker_id = NULL, lease_expires_at = NULL, available_at = ?
                WHERE run_id = ? AND state = 'processing'""",
                (clock, run_id),
            )
            if claimed.rowcount != 1:  # pragma: no cover - another recover won
                continue
            # Reset the run so the FSM can walk again from triage: everything it wrote is
            # already in the hash chain, so restarting appends rather than rewrites.
            conn.execute(
                "UPDATE runs SET status = 'QUEUED', current_step = 'queued', finished_at = NULL WHERE id = ?",
                (run_id,),
            )
            requeued.append(run_id)
    return requeued


def stats(db: Database) -> dict[str, int]:
    """Counts by state, for a health endpoint and for tests."""

    with db._lock, db.connect() as conn:
        rows = conn.execute(
            "SELECT state, COUNT(*) AS n FROM run_queue GROUP BY state"
        ).fetchall()
    counts = {"pending": 0, "processing": 0, "done": 0, "dead": 0}
    for raw in rows:
        record = dict(raw)
        counts[str(record["state"])] = int(record["n"])
    return counts


class Worker:
    """Pull runs off the queue and execute them with the investigation engine."""

    def __init__(
        self,
        db: Database,
        engine: Any,
        *,
        name: str = "worker-1",
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        idle_sleep: float = 1.0,
    ):
        self.db = db
        self.engine = engine
        self.name = name
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self.idle_sleep = idle_sleep
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run_once(self) -> Job | None:
        """Execute at most one job. ``None`` means the queue was empty."""

        try:
            job = claim_next(
                self.db,
                worker_id=self.name,
                lease_seconds=self.lease_seconds,
                max_attempts=self.max_attempts,
            )
        except QueueEmpty:
            return None

        try:
            self.engine.run(job.run_id)
        except Exception as exc:  # pragma: no cover - defensive worker boundary
            state = fail(
                self.db,
                run_id=job.run_id,
                error=f"{type(exc).__name__}: {exc}",
                max_attempts=self.max_attempts,
            )
            if state == "dead":
                self.db.update_run(job.run_id, status="FAILED", error=str(exc)[:500], finished_at=utc_now())
            return job

        run = self.db.get_run(job.run_id)
        status = (run or {}).get("status")
        if status in {"AWAITING_APPROVAL", "COMPLETED"}:
            complete(self.db, run_id=job.run_id)
        else:
            # The FSM stopped somewhere unexpected. Treat it as a failure so the retry
            # budget applies instead of leaving a silently stuck row.
            state = fail(
                self.db,
                run_id=job.run_id,
                error=f"run ended in status {status!r}",
                max_attempts=self.max_attempts,
            )
            if state == "dead":
                self.db.update_run(
                    job.run_id, status="FAILED", error=f"stuck in {status}", finished_at=utc_now()
                )
        return job

    def serve_forever(self) -> None:  # pragma: no cover - loop, exercised via run_once
        while not self._stop.is_set():
            job = self.run_once()
            if job is None:
                time.sleep(self.idle_sleep)


def run_pending(db: Database, engine: Any, *, worker_name: str = "drain", limit: int = 100) -> int:
    """Drain the queue synchronously. Used by tests and by a single-process mode."""

    executed = 0
    for _ in range(limit):
        job = Worker(db, engine, name=worker_name, idle_sleep=0).run_once()
        if job is None:
            break
        executed += 1
    return executed
