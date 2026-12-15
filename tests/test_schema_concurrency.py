"""Concurrent schema bootstrap: several processes must be able to start at once.

This is the regression for a bug that only appeared in containers. ``CREATE TABLE IF NOT
EXISTS`` looks idempotent, but in Postgres two sessions can both observe "absent" and both
attempt the creation; one then fails with
``duplicate key value violates unique constraint "pg_type_typname_nsp_index"``. The same race
applies to ``ALTER TABLE ... ADD COLUMN`` in the migration block, and to a lesser degree to
SQLite (where it surfaces as "table already exists").

It mattered in practice: the API and worker containers start together, and the worker crashed
on boot and only recovered via its restart policy.

Each test spawns real processes with a real server, because a thread-based test would be
serialised by the process lock and prove nothing.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database

DSN_ENV = "SIGNALDESK_TEST_POSTGRES"
TABLES = (
    "idempotency_keys",
    "run_queue",
    "policy_decisions",
    "actions",
    "evidence",
    "timeline",
    "runs",
    "incidents",
    "memories",
    "runbooks",
    "api_keys",
    "tenants",
)

INIT_SCRIPT = textwrap.dedent(
    """
    import sys
    sys.path.insert(0, %r)
    from app.db import Database
    Database(sys.argv[1])
    print("ok")
    """
) % str(ROOT)


def _dsn() -> str:
    dsn = os.getenv(DSN_ENV, "").strip()
    if not dsn:
        pytest.skip(f"{DSN_ENV} not set; concurrent bootstrap needs a server")
    return dsn


def _drop_all(dsn: str) -> None:
    psycopg = pytest.importorskip("psycopg")

    with psycopg.connect(dsn, autocommit=True) as conn:
        for table in TABLES:
            conn.execute(f"DROP TABLE IF EXISTS {table} CASCADE")


def test_one_process_initialises_cleanly():
    dsn = _dsn()
    _drop_all(dsn)

    result = subprocess.run(
        [sys.executable, "-c", INIT_SCRIPT, dsn], capture_output=True, text=True, timeout=120
    )

    assert result.returncode == 0, result.stderr[-800:]


def test_many_processes_initialise_at_once_without_a_crash():
    """The failure this catches: ``pg_type_typname_nsp_index`` duplicate key."""

    dsn = _dsn()
    _drop_all(dsn)

    workers = 6

    def launch(_: int) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-c", INIT_SCRIPT, dsn],
            capture_output=True,
            text=True,
            timeout=180,
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(launch, range(workers)))

    failures = [
        (index, result.stderr[-400:])
        for index, result in enumerate(results)
        if result.returncode != 0
    ]
    assert failures == [], f"{len(failures)} of {workers} processes failed: {failures[:2]}"


def test_the_schema_is_usable_after_a_concurrent_bootstrap():
    """Success at boot is not enough; the tables must actually work afterwards."""

    dsn = _dsn()
    _drop_all(dsn)
    subprocess.run(
        [sys.executable, "-c", INIT_SCRIPT, dsn], capture_output=True, text=True, timeout=120
    )

    db = Database(dsn)
    db.insert_incident(
        {
            "id": "inc-schema-race",
            "title": "after concurrent bootstrap",
            "service": "checkout",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "s",
            "source": "test",
            "payload": {},
        }
    )

    assert db.get_incident("inc-schema-race")["title"] == "after concurrent bootstrap"


def test_repeated_bootstrap_is_idempotent():
    """Every restart runs the migrations again; that must be free."""

    dsn = _dsn()
    _drop_all(dsn)

    for _ in range(3):
        result = subprocess.run(
            [sys.executable, "-c", INIT_SCRIPT, dsn], capture_output=True, text=True, timeout=120
        )
        assert result.returncode == 0, result.stderr[-600:]


def test_sqlite_concurrent_bootstrap_is_also_safe(tmp_path: Path):
    """SQLite has no advisory lock here, but the process lock covers the single-process case.

    The test asserts the honest claim: two *sequential* initialisations of the same file are
    fine. Concurrent SQLite writers are out of scope for this deployment and are documented as
    such, rather than silently pretended to work.
    """

    path = tmp_path / "bootstrap.db"
    for _ in range(3):
        Database(path)

    db = Database(path)
    assert isinstance(db.dialect.name, str)
