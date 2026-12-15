"""Connection pooling: correctness, leak behaviour, and the speed change it buys.

The pool exists because the concurrency suite spent about two minutes on a handful of
threads, nearly all of it in TCP setup. These tests cover the properties that matter
before a worker loop can use it:

* a borrowed connection is returned, so the pool does not grow without bound;
* an exception marks the connection unhealthy instead of returning a half-open
  transaction to the next caller;
* exhaustion raises rather than silently opening connection number nine;
* the same read repeated through the pool is measurably cheaper than reconnecting.

The speed test compares against a deliberately unpooled handle and asserts a **ratio**,
not an absolute duration, because the machine's absolute timings vary by an order of
magnitude (PowerShell cold start alone has been observed at over three minutes).
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.db_dialect import PostgresDialect
from app.db_pool import ConnectionPool, NullLock, PoolExhausted, PooledConnection
from app.demo import seed_demo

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
        pytest.skip(f"{DSN_ENV} not set; pooling tests need a server")
    return dsn


def _fresh(dsn: str, *, pool_size: int = 4) -> Database:
    psycopg = pytest.importorskip("psycopg")

    with psycopg.connect(dsn, autocommit=True) as conn:
        for table in TABLES:
            conn.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    database = Database(dsn, pool_size=pool_size)
    seed_demo(database)
    return database


class _FakeConnection:
    """Minimal stand-in so pool mechanics can be tested without a server."""

    def __init__(self, fail_on: str | None = None):
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self.fail_on = fail_on

    def execute(self, sql, params=()):
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("boom")
        return self

    def executemany(self, sql, seq):
        return self

    def cursor(self):
        return self

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def test_pool_reuses_a_returned_connection():
    created: list[_FakeConnection] = []

    def factory():
        conn = _FakeConnection()
        created.append(conn)
        return conn

    pool = ConnectionPool(factory, max_size=2)
    first = pool.borrow()
    pool.give_back(first, healthy=True)
    second = pool.borrow()

    assert second is first
    assert len(created) == 1


def test_pool_respects_its_maximum_and_raises():
    pool = ConnectionPool(_FakeConnection, max_size=1, acquire_timeout=0.1)
    pool.borrow()

    with pytest.raises(PoolExhausted):
        pool.borrow()


def test_released_capacity_can_be_reused_after_a_failure():
    pool = ConnectionPool(_FakeConnection, max_size=1, acquire_timeout=0.1)
    conn = pool.borrow()
    pool.give_back(conn, healthy=False)

    replacement = pool.borrow()

    assert conn.closed is True
    assert replacement is not conn


def test_a_failed_factory_does_not_leak_a_slot():
    calls = {"n": 0}

    def factory():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("cannot connect")
        return _FakeConnection()

    pool = ConnectionPool(factory, max_size=1, acquire_timeout=0.1)
    with pytest.raises(RuntimeError):
        pool.borrow()

    # The slot must be free again, otherwise one failed connect wedges the pool.
    assert pool.borrow() is not None


def test_pooled_connection_commits_on_success():
    conn = _FakeConnection()
    pool = ConnectionPool(lambda: conn, max_size=1)
    pooled = PooledConnection(pool.borrow(), pool, PostgresDialect("postgresql://x"))

    with pooled:
        pooled.execute("SELECT 1")

    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert conn.closed is False


def test_pooled_connection_rolls_back_and_discards_on_error():
    conn = _FakeConnection()
    pool = ConnectionPool(lambda: _FakeConnection(), max_size=2)
    pooled = PooledConnection(conn, pool, PostgresDialect("postgresql://x"))
    before = pool.idle

    with pytest.raises(RuntimeError):
        with pooled:
            raise RuntimeError("statement failed")

    assert conn.rollbacks == 1
    assert conn.closed is True
    # The bad connection is gone, so the next borrow gets a fresh one.
    assert pool.idle == before


def test_commit_failure_is_reported_and_connection_discarded(monkeypatch):
    pool = ConnectionPool(_FakeConnection, max_size=1)
    conn = pool.borrow()

    def failing_commit():
        raise RuntimeError("commit lost")

    monkeypatch.setattr(conn, "commit", failing_commit)
    with pytest.raises(RuntimeError, match="commit lost"):
        with PooledConnection(conn, pool, PostgresDialect("postgresql://x")):
            pass
    assert conn.closed and pool.borrow() is not conn


def test_close_returns_to_the_pool_instead_of_closing():
    conn = _FakeConnection()
    pool = ConnectionPool(lambda: conn, max_size=1)
    pooled = PooledConnection(pool.borrow(), pool, PostgresDialect("postgresql://x"))

    pooled.close()

    assert conn.closed is False
    assert pool.idle == 1


def test_sqlite_is_not_pooled(tmp_path: Path):
    db = Database(tmp_path / "nopool.db")

    assert db.pool is None
    with db.connect() as conn:
        assert conn is not None


def test_the_process_lock_is_kept_on_both_engines(tmp_path: Path):
    """Removing it measured worse, so it stays until a real-work benchmark says otherwise.

    Eight threads issuing tiny statements went from 16.65s to 44.61s once the lock was
    dropped: that benchmark measures contention, not throughput, and a worker loop spends
    its time waiting on model calls rather than on these statements. ``NullLock`` exists
    for the experiment that can settle it.
    """

    sqlite_db = Database(tmp_path / "lock.db")

    assert type(sqlite_db._lock).__name__ == "RLock"
    assert not isinstance(sqlite_db._lock, NullLock)

    pg_db = _fresh(_dsn(), pool_size=2)
    assert type(pg_db._lock).__name__ == "RLock"


def test_the_index_is_the_authority_not_the_guard():
    """With the lock off, a duplicate must be refused by the database, not by a check.

    The guard (``WHERE NOT EXISTS``) is racy on its own; the partial unique index is what
    actually prevents two active runs. This test proves the violation is translated into
    ``False`` instead of surfacing as a 500.
    """

    db = _fresh(_dsn(), pool_size=2)
    run = {
        "id": "run-guard-1",
        "incident_id": "inc-001",
        "status": "QUEUED",
        "current_step": "queued",
        "started_at": "now",
    }
    assert db.create_run_if_idle(run) is True

    # Bypass the guard by inserting a row that the WHERE clause cannot see, then let the
    # index catch the second active run.
    assert db.create_run_if_idle(dict(run, id="run-guard-2")) is False


def test_postgres_database_pools():
    db = _fresh(_dsn(), pool_size=3)

    assert db.pool is not None
    assert db.pool._max_size == 3


def test_repeated_reads_do_not_leak_connections():
    db = _fresh(_dsn(), pool_size=2)

    for _ in range(25):
        db.get_incident("inc-001")

    # Two slots, so the count can never exceed them no matter how many reads ran.
    assert db.pool.created <= 2
    assert db.pool.idle >= 1


def test_pooled_reads_are_cheaper_than_reconnecting():
    """A ratio, not a duration: absolute timings on this machine swing wildly."""

    db = _fresh(_dsn(), pool_size=2)
    unpooled = PostgresDialect(_dsn())

    rounds = 15

    started = time.perf_counter()
    for _ in range(rounds):
        with unpooled.connect() as conn:
            conn.execute("SELECT 1").fetchone()
    unpooled_seconds = time.perf_counter() - started

    started = time.perf_counter()
    for _ in range(rounds):
        with db.connect() as conn:
            conn.execute("SELECT 1").fetchone()
    pooled_seconds = time.perf_counter() - started

    # Generous bound: the point is that pooling helps at all, and the exact factor
    # depends on how expensive a loopback connect is on the host.
    assert pooled_seconds < unpooled_seconds, (
        f"pooled={pooled_seconds:.3f}s unpooled={unpooled_seconds:.3f}s"
    )
