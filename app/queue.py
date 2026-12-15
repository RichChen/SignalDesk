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
4. **A lease is fenced.** Each claim carries a random token. Renewal and terminal queue
   writes require the worker id and token, so a worker that resumes after expiry cannot
   complete or requeue a newer worker's claim. ``Worker`` renews its lease in a small
   heartbeat thread while the engine is running.

The queue does not decide whether a run should exist; ``InvestigationEngine.start`` still
does, including the one-active-run guard (G-25). This only decides who executes it.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .db import Database, insert_queue_entry, utc_now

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
    lease_token: str


def enqueue(db: Database, *, run_id: str, incident_id: str, available_at: str | None = None) -> None:
    """Make a run claimable. Idempotent so a retried start cannot queue twice."""

    with db._lock, db.connect() as conn:
        insert_queue_entry(conn, run_id, incident_id, available_at)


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

            lease_token = uuid.uuid4().hex
            updated = conn.execute(
                """UPDATE run_queue
                SET state = 'processing', worker_id = ?, lease_expires_at = ?,
                    attempts = attempts + 1, claimed_at = ?, lease_token = ?
                WHERE run_id = ? AND state = 'pending'""",
                (worker_id, _shift(lease_seconds), clock, lease_token, candidate["run_id"]),
            )
            if updated.rowcount == 1:
                return Job(
                    run_id=candidate["run_id"],
                    incident_id=candidate["incident_id"],
                    attempts=candidate["attempts"] + 1,
                    worker_id=worker_id,
                    lease_token=lease_token,
                )
            # Lost the CAS; another worker took it. Look for the next candidate.
    raise QueueEmpty("no run could be claimed")


def complete(
    db: Database,
    *,
    run_id: str,
    worker_id: str | None = None,
    lease_token: str | None = None,
) -> bool:
    """Mark a run finished. Called after the FSM reaches a terminal state."""

    if (worker_id is None) != (lease_token is None):
        return False

    with db._lock, db.connect() as conn:
        query = (
            """UPDATE run_queue SET state = 'done', lease_expires_at = NULL,
            worker_id = NULL, lease_token = NULL, completed_at = ?
            WHERE run_id = ?"""
        )
        params: list[Any] = [utc_now(), run_id]
        if worker_id is not None and lease_token is not None:
            query += " AND state = 'processing' AND worker_id = ? AND lease_token = ?"
            params.extend([worker_id, lease_token])
        cursor = conn.execute(query, params)
        return cursor.rowcount == 1


def fail(
    db: Database,
    *,
    run_id: str,
    error: str,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    retry_after_seconds: int = 0,
    worker_id: str | None = None,
    lease_token: str | None = None,
) -> str:
    """Record a failure and decide between retry and dead-lettering.

    Returns the resulting state so the caller (and the test) can assert the decision
    instead of inferring it from side effects.
    """

    if (worker_id is None) != (lease_token is None):
        return "stale"

    with db._lock, db.connect() as conn:
        row = conn.execute(
            "SELECT attempts, state, worker_id, lease_token FROM run_queue WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        guard = ""
        guard_params: list[Any] = []
        if worker_id is not None and lease_token is not None:
            if row is None:
                return "stale"
            current = dict(row)
            if current.get("state") != "processing" or current.get("worker_id") != worker_id or current.get("lease_token") != lease_token:
                return "stale"
            guard = " AND state = 'processing' AND worker_id = ? AND lease_token = ?"
            guard_params = [worker_id, lease_token]
        attempts = int(dict(row)["attempts"]) if row else max_attempts
        if attempts >= max_attempts:
            cursor = conn.execute(
                """UPDATE run_queue SET state = 'dead', last_error = ?, lease_expires_at = NULL,
                worker_id = NULL, lease_token = NULL
                WHERE run_id = ?""" + guard,
                [error[:500], run_id, *guard_params],
            )
            if cursor.rowcount != 1 and guard:
                return "stale"
            return "dead"
        cursor = conn.execute(
            """UPDATE run_queue
            SET state = 'pending', last_error = ?, lease_expires_at = NULL,
                worker_id = NULL, lease_token = NULL, available_at = ?
            WHERE run_id = ?""" + guard,
            [error[:500], _shift(retry_after_seconds), run_id, *guard_params],
        )
        if cursor.rowcount != 1 and guard:
            return "stale"
        return "pending"


def renew_lease(
    db: Database,
    *,
    run_id: str,
    worker_id: str,
    lease_token: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    """Extend a lease only for the worker that owns its fencing token."""

    with db._lock, db.connect() as conn:
        cursor = conn.execute(
            """UPDATE run_queue SET lease_expires_at = ?
            WHERE run_id = ? AND state = 'processing' AND worker_id = ? AND lease_token = ?""",
            (_shift(lease_seconds), run_id, worker_id, lease_token),
        )
        return cursor.rowcount == 1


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
            """SELECT run_id, attempts, lease_token FROM run_queue
            WHERE state = 'processing' AND lease_expires_at < ? ORDER BY run_id""",
            (clock,),
        ).fetchall()

        for raw in rows:
            record = dict(raw)
            run_id = record["run_id"]
            # Under Postgres READ COMMITTED the initial scan does not lock the row.
            # Recheck the observed ownership and expiry under a write lock before
            # touching the run. Legacy processing rows may have a NULL lease token.
            locked = conn.execute(
                """UPDATE run_queue SET state = state WHERE run_id = ? AND state = 'processing'
                AND attempts = ? AND COALESCE(lease_token, '') = ? AND lease_expires_at < ?""",
                (run_id, record["attempts"], record["lease_token"] or "", clock),
            )
            if locked.rowcount != 1:
                continue
            run_row = conn.execute("SELECT status, version FROM runs WHERE id = ?", (run_id,)).fetchone()
            run_status = str(dict(run_row)["status"]) if run_row else ""
            # A worker can die after the FSM reaches a terminal state but before it marks
            # the queue row done. Replaying such a run would append a second action and
            # evidence chain, so reconcile the queue instead of restarting the FSM.
            if run_status in {"AWAITING_APPROVAL", "ABSTAINED", "COMPLETED"}:
                conn.execute(
                    """UPDATE run_queue SET state = 'done', lease_expires_at = NULL,
                    worker_id = NULL, lease_token = NULL, completed_at = ?
                    WHERE run_id = ? AND state = 'processing'""",
                    (clock, run_id),
                )
                continue
            if run_status == "FAILED":
                conn.execute(
                    """UPDATE run_queue SET state = 'dead', lease_expires_at = NULL,
                    worker_id = NULL, lease_token = NULL, last_error = ?
                    WHERE run_id = ? AND state = 'processing'""",
                    ("run already failed before lease recovery", run_id),
                )
                continue
            if int(record["attempts"]) >= max_attempts:
                conn.execute(
                    """UPDATE run_queue SET state = 'dead', lease_expires_at = NULL,
                    worker_id = NULL, lease_token = NULL, last_error = ? WHERE run_id = ?""",
                    ("lease expired with no attempts left", run_id),
                )
                conn.execute(
                    "UPDATE runs SET status = 'FAILED', error = ?, finished_at = ? WHERE id = ?",
                    ("worker lease expired", clock, run_id),
                )
                continue

            claimed = conn.execute(
                """UPDATE run_queue
                SET state = 'pending', worker_id = NULL, lease_expires_at = NULL,
                    lease_token = NULL, available_at = ?
                WHERE run_id = ? AND state = 'processing'""",
                (clock, run_id),
            )
            if claimed.rowcount != 1:  # pragma: no cover - another recover won
                continue
            # Reset the run so the FSM can walk again from triage: everything it wrote is
            # already in the hash chain, so restarting appends rather than rewrites.
            conn.execute(
                "UPDATE runs SET status = 'QUEUED', current_step = 'queued', finished_at = NULL, version = COALESCE(version, 1) + 1 WHERE id = ?",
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

        heartbeat_stop = threading.Event()
        heartbeat = None
        if self.lease_seconds > 0:
            heartbeat = threading.Thread(
                target=self._renew_until_done,
                args=(job, heartbeat_stop),
                daemon=True,
            )
            heartbeat.start()
        try:
            run_with_lease = getattr(self.engine, "run_with_lease", None)
            if run_with_lease is not None:
                run_with_lease(job.run_id, job.worker_id, job.lease_token)
            else:
                self.engine.run(job.run_id)
        except Exception as exc:  # pragma: no cover - defensive worker boundary
            state = fail(
                self.db,
                run_id=job.run_id,
                error=f"{type(exc).__name__}: {exc}",
                max_attempts=self.max_attempts,
                worker_id=job.worker_id,
                lease_token=job.lease_token,
            )
            if state == "pending":
                self.db.update_run(
                    job.run_id,
                    status="QUEUED",
                    current_step="queued",
                    finished_at=None,
                    error=None,
                )
            if state == "dead":
                self.db.update_run(job.run_id, status="FAILED", error=str(exc)[:500], finished_at=utc_now())
            return job
        finally:
            heartbeat_stop.set()
            if heartbeat is not None:
                heartbeat.join(timeout=1.0)

        run = self.db.get_run(job.run_id)
        status = (run or {}).get("status")
        if status in {"AWAITING_APPROVAL", "ABSTAINED", "COMPLETED"}:
            complete(
                self.db,
                run_id=job.run_id,
                worker_id=job.worker_id,
                lease_token=job.lease_token,
            )
        else:
            # The FSM stopped somewhere unexpected. Treat it as a failure so the retry
            # budget applies instead of leaving a silently stuck row.
            state = fail(
                self.db,
                run_id=job.run_id,
                error=f"run ended in status {status!r}",
                max_attempts=self.max_attempts,
                worker_id=job.worker_id,
                lease_token=job.lease_token,
            )
            if state == "pending":
                self.db.update_run(
                    job.run_id,
                    status="QUEUED",
                    current_step="queued",
                    finished_at=None,
                    error=None,
                )
            if state == "dead":
                self.db.update_run(
                    job.run_id, status="FAILED", error=f"stuck in {status}", finished_at=utc_now()
                )
        return job

    def _renew_until_done(self, job: Job, stop: threading.Event) -> None:
        interval = max(0.1, self.lease_seconds / 3)
        while not stop.wait(interval):
            if not renew_lease(
                self.db,
                run_id=job.run_id,
                worker_id=job.worker_id,
                lease_token=job.lease_token,
                lease_seconds=self.lease_seconds,
            ):
                return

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
