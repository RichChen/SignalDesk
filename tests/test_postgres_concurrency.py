"""Idempotency under real Postgres concurrency, and the one-active-run rule.

The SQLite tests prove the in-process lock. This module proves the part that matters for
multiple workers: when several connections race for the same key, the database — not a
Python lock — decides the winner, and exactly one side effect happens.

It also covers the second half of the duplicate problem, which is not about keys at all:
two concurrent ``investigate`` calls on one incident. A partial unique index makes the
database the arbiter there, because a check-then-insert can be interleaved by two
workers while an index cannot.

Skipped unless ``SIGNALDESK_TEST_POSTGRES`` points at a server.
"""

from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.demo import seed_demo
from app.idempotency import IdempotencyInFlight, new_key, run_once

DSN_ENV = "SIGNALDESK_TEST_POSTGRES"
TABLES = (
    "idempotency_keys",
    "policy_decisions",
    "actions",
    "evidence",
    "timeline",
    "runs",
    "incidents",
    "memories",
    "runbooks",
)


def _dsn() -> str:
    dsn = os.getenv(DSN_ENV, "").strip()
    if not dsn:
        pytest.skip(f"{DSN_ENV} not set; Postgres concurrency is opt-in")
    return dsn


@pytest.fixture()
def pg() -> Database:
    dsn = _dsn()
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(dsn, autocommit=True) as conn:
        for table in TABLES:
            conn.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    database = Database(dsn)
    seed_demo(database)
    return database


def test_parallel_workers_produce_exactly_one_side_effect(pg: Database):
    """Eight connections, one key: one action, seven replays or in-flight refusals."""

    key = new_key()
    body = {"title": "duplicate webhook", "service": "checkout"}
    runs: list[dict] = []
    refusals: list[BaseException] = []
    counter = {"value": 0}

    def worker(_: int) -> None:
        try:
            runs.append(
                run_once(
                    pg,
                    key=key,
                    scope="incident.create",
                    body=body,
                    action=lambda: {"ran": counter.__setitem__("value", counter["value"] + 1)},
                )
            )
        except IdempotencyInFlight as exc:
            refusals.append(exc)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(8)))

    assert counter["value"] == 1, "the guarded action ran more than once"
    # Every caller either got the replayed response or was told the work is in flight.
    assert len(runs) + len(refusals) == 8
    assert all(result == {"ran": None} for result in runs)


def test_the_winner_is_visible_to_every_later_caller(pg: Database):
    key = new_key()
    body = {"title": "retry storm", "service": "checkout"}

    run_once(pg, key=key, scope="incident.create", body=body, action=lambda: {"id": "inc-once"})

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda _: run_once(
                    pg, key=key, scope="incident.create", body=body, action=lambda: {"id": "inc-twice"}
                ),
                range(4),
            )
        )

    assert results == [{"id": "inc-once"}] * 4


def test_one_active_run_per_incident_is_enforced_by_the_database(pg: Database):
    """Two concurrent investigations must not both start."""

    incident = pg.get_incident("inc-001")
    assert incident is not None

    def start(index: int) -> bool:
        return pg.create_run_if_idle(
            {
                "id": f"run-race-{index}",
                "incident_id": "inc-001",
                "status": "QUEUED",
                "current_step": "queued",
                "started_at": "now",
            }
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(start, range(6)))

    assert sum(outcomes) == 1, "more than one active run was created"
    active = [run for run in pg.list_runs("inc-001") if run["status"] in {"QUEUED", "RUNNING"}]
    assert len(active) == 1


def test_a_finished_run_frees_the_incident_for_another(pg: Database):
    """Re-investigating after completion is legitimate, so the guard must not be permanent."""

    assert pg.create_run_if_idle(
        {
            "id": "run-first",
            "incident_id": "inc-001",
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )
    assert not pg.create_run_if_idle(
        {
            "id": "run-blocked",
            "incident_id": "inc-001",
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )

    pg.update_run("run-first", status="AWAITING_APPROVAL")

    assert pg.create_run_if_idle(
        {
            "id": "run-second",
            "incident_id": "inc-001",
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )


def test_release_after_failure_allows_a_real_retry_under_contention(pg: Database):
    key = new_key()
    body = {"title": "flaky upstream", "service": "checkout"}
    attempts = {"count": 0}

    def flaky() -> dict:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("first attempt fails")
        return {"ok": True}

    with pytest.raises(RuntimeError):
        run_once(pg, key=key, scope="incident.create", body=body, action=flaky)

    assert run_once(pg, key=key, scope="incident.create", body=body, action=flaky) == {"ok": True}
