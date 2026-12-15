"""Small, repeatable Postgres operations smoke harness.

The harness intentionally has two honest outcomes:

* without ``SIGNALDESK_TEST_POSTGRES`` it prints an explicit ``SKIP`` and exits 0;
* with a DSN it runs the schema migration rehearsal and real multi-client queue
  claim/fencing checks against that server.

It never substitutes SQLite for Postgres.  The probe rows use a unique prefix and
are left in the database so an operator can inspect them after a run; use an
isolated database for CI or a throw-away drill environment.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.queue import QueueEmpty, claim_next, complete, enqueue, recover_stale, stats


DSN_ENV = "SIGNALDESK_TEST_POSTGRES"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dsn",
        default=os.getenv(DSN_ENV, "").strip(),
        help=f"Postgres DSN (defaults to ${DSN_ENV})",
    )
    return parser


def _setup_run(db: Database, prefix: str) -> str:
    suffix = uuid.uuid4().hex[:10]
    incident_id = f"inc-pg-ops-{prefix}-{suffix}"
    run_id = f"run-pg-ops-{prefix}-{suffix}"
    db.insert_incident(
        {
            "id": incident_id,
            "title": "Postgres operations smoke probe",
            "service": "postgres-ops-probe",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "ephemeral queue probe",
            "source": "postgres_ops_smoke",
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
    return run_id


def migration_rehearsal(db: Database) -> None:
    """Run the additive bootstrap twice and verify the migrated columns exist."""

    # Database() already bootstraps once. Running it again is the restart/migration
    # rehearsal: the advisory lock and additive ALTERs must be idempotent.
    db.init_schema()
    db.init_schema()
    import psycopg

    required = {
        "run_queue": {"lease_token", "state", "available_at"},
        "idempotency_keys": {"claim_token", "state", "request_hash"},
        "runbooks": {"version", "status", "source_type"},
    }
    with psycopg.connect(db.path) as conn:
        for table, columns in required.items():
            rows = conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = %s",
                (table,),
            ).fetchall()
            actual = {str(row[0]) for row in rows}
            missing = columns - actual
            if missing:
                raise AssertionError(f"migration rehearsal missing {table} columns: {sorted(missing)}")
    print("PASS migration rehearsal (bootstrap is restart-safe and required columns exist)")


def queue_claim_and_fencing(db: Database) -> None:
    run_id = _setup_run(db, "claim")
    clients = [Database(db.path) for _ in range(8)]

    def try_claim(index: int):
        try:
            return claim_next(clients[index], worker_id=f"pg-ops-worker-{index}")
        except QueueEmpty:
            return None

    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        jobs = list(pool.map(try_claim, range(len(clients))))
    winners = [job for job in jobs if job is not None]
    if len(winners) != 1 or winners[0].run_id != run_id:
        raise AssertionError(f"expected one claimant for {run_id}, got {len(winners)}")
    winner = winners[0]
    if not complete(
        clients[0],
        run_id=winner.run_id,
        worker_id=winner.worker_id,
        lease_token=winner.lease_token,
    ):
        raise AssertionError("winning queue lease could not complete")
    print("PASS queue claim (8 real clients produced one winner)")

    run_id = _setup_run(db, "fence")
    old_client = Database(db.path)
    fresh_client = Database(db.path)
    old = claim_next(old_client, worker_id="pg-ops-old", lease_seconds=-1)
    if recover_stale(db) != [run_id]:
        raise AssertionError("expired lease was not requeued")
    fresh = claim_next(fresh_client, worker_id="pg-ops-fresh", lease_seconds=60)
    if old.lease_token == fresh.lease_token:
        raise AssertionError("reclaim did not rotate the fencing token")
    if complete(
        old_client,
        run_id=run_id,
        worker_id=old.worker_id,
        lease_token=old.lease_token,
    ):
        raise AssertionError("stale worker completed a reclaimed lease")
    if not complete(
        fresh_client,
        run_id=run_id,
        worker_id=fresh.worker_id,
        lease_token=fresh.lease_token,
    ):
        raise AssertionError("fresh worker could not complete reclaimed lease")
    if stats(db)["done"] < 2:
        raise AssertionError("queue stats did not record completed probes")
    print("PASS fencing (expired lease rotated token and fenced stale worker)")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    dsn = args.dsn.strip()
    if not dsn:
        print(f"SKIP: {DSN_ENV} is not set; no Postgres evidence was collected")
        return 0
    if not dsn.lower().startswith(("postgres://", "postgresql://")):
        print("FAIL: --dsn must be a postgres:// or postgresql:// URL", file=sys.stderr)
        return 2
    try:
        db = Database(dsn)
        migration_rehearsal(db)
        queue_claim_and_fencing(db)
    except Exception as exc:
        print(f"FAIL postgres ops smoke: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print("PASS postgres ops smoke (real Postgres server)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
