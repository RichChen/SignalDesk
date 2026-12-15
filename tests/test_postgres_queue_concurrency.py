"""Queue ownership under real Postgres concurrency.

SQLite tests cover the queue semantics behind an in-process lock. These cases use separate
Database instances, each with its own connection pool, so the database arbitrates competing
claims and fencing tokens across worker-like clients.

The module is opt-in through ``SIGNALDESK_TEST_POSTGRES``. The default suite skips it when no
isolated Postgres server is available instead of presenting SQLite results as production proof.
"""

from __future__ import annotations

import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.db_pool import PooledConnection
from app.queue import QueueEmpty, claim_next, complete, enqueue, recover_stale, renew_lease

DSN_ENV = "SIGNALDESK_TEST_POSTGRES"


def _dsn() -> str:
    dsn = os.getenv(DSN_ENV, "").strip()
    if not dsn:
        pytest.skip(f"{DSN_ENV} not set; Postgres queue concurrency is opt-in")
    return dsn


def _setup_run(db: Database, prefix: str) -> tuple[str, str]:
    suffix = uuid.uuid4().hex[:10]
    incident_id = f"inc-pg-queue-{prefix}-{suffix}"
    run_id = f"run-pg-queue-{prefix}-{suffix}"
    db.insert_incident(
        {
            "id": incident_id,
            "title": "Postgres queue concurrency probe",
            "service": "queue-probe",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "queue concurrency probe",
            "source": "test",
            "payload": {},
        }
    )
    db.create_run(
        {
            "id": run_id,
            "incident_id": incident_id,
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )
    enqueue(db, run_id=run_id, incident_id=incident_id)
    return run_id, incident_id


def test_parallel_postgres_workers_have_one_claim_winner():
    dsn = _dsn()
    setup = Database(dsn)
    run_id, _ = _setup_run(setup, "claim")
    clients = [Database(dsn) for _ in range(8)]

    def try_claim(index: int):
        try:
            return claim_next(clients[index], worker_id=f"pg-worker-{index}")
        except QueueEmpty:
            return None

    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        jobs = list(pool.map(try_claim, range(len(clients))))

    winners = [job for job in jobs if job is not None]
    assert len(winners) == 1
    winner = winners[0]
    assert winner.run_id == run_id
    assert complete(
        clients[0],
        run_id=winner.run_id,
        worker_id=winner.worker_id,
        lease_token=winner.lease_token,
    ) is True
    with setup.connect() as conn:
        row = conn.execute("SELECT state FROM run_queue WHERE run_id = ?", (run_id,)).fetchone()
    assert row["state"] == "done"


def test_postgres_recovery_rechecks_lease_renewed_after_scan(monkeypatch):
    dsn = _dsn()
    owner, recovery = Database(dsn), Database(dsn)
    run_id, _ = _setup_run(owner, "renew-during-scan")
    old = claim_next(owner, worker_id="still-working", lease_seconds=-10)
    assert old.run_id == run_id
    execute = PooledConnection.execute
    renewed = []

    def renew_after_scan(conn, sql, params=()):
        if "UPDATE run_queue SET state = state" in sql and params[0] == run_id:
            renewed.append(renew_lease(owner, run_id=run_id, worker_id=old.worker_id,
                                       lease_token=old.lease_token, lease_seconds=600))
        return execute(conn, sql, params)

    monkeypatch.setattr(PooledConnection, "execute", renew_after_scan)
    assert run_id not in recover_stale(recovery)
    assert renewed == [True]
    assert complete(owner, run_id=run_id, worker_id=old.worker_id, lease_token=old.lease_token)


def test_postgres_reclaim_fences_the_old_worker():
    dsn = _dsn()
    setup = Database(dsn)
    run_id, _ = _setup_run(setup, "fence")
    old_client = Database(dsn)
    fresh_client = Database(dsn)

    old = claim_next(old_client, worker_id="pg-old", lease_seconds=-1)
    assert recover_stale(setup) == [run_id]
    fresh = claim_next(fresh_client, worker_id="pg-fresh", lease_seconds=60)

    assert old.lease_token != fresh.lease_token
    assert complete(
        old_client,
        run_id=run_id,
        worker_id=old.worker_id,
        lease_token=old.lease_token,
    ) is False
    assert complete(
        fresh_client,
        run_id=run_id,
        worker_id=fresh.worker_id,
        lease_token=fresh.lease_token,
    ) is True
    with setup.connect() as conn:
        row = conn.execute("SELECT state FROM run_queue WHERE run_id = ?", (run_id,)).fetchone()
    assert row["state"] == "done"
