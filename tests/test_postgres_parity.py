"""Run the domain flow against Postgres and compare it to SQLite.

This is the verification that matters for the storage seam: the same statements, the
same domain calls, two engines, identical observable results. It is not a benchmark and
it does not claim production readiness — it answers one question, "does the dialect
translation preserve behaviour", with a real Postgres, not a mock.

The DSN comes from ``SIGNALDESK_TEST_POSTGRES``. Without it the module skips, so the
default suite never needs a database server.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.db_dialect import PostgresDialect, SqliteDialect, dialect_for, upsert_sql
from app.demo import seed_demo
from app.investigator import InvestigationEngine

DSN_ENV = "SIGNALDESK_TEST_POSTGRES"


def _dsn() -> str:
    dsn = os.getenv(DSN_ENV, "").strip()
    if not dsn:
        pytest.skip(f"{DSN_ENV} not set; Postgres parity is opt-in")
    return dsn


def _fresh_postgres(dsn: str) -> Database:
    """Drop and recreate the schema so each run starts from nothing."""

    psycopg = pytest.importorskip("psycopg")

    with psycopg.connect(dsn, autocommit=True) as conn:
        for table in (
            "policy_decisions",
            "actions",
            "evidence",
            "timeline",
            "runs",
            "incidents",
            "memories",
            "runbooks",
        ):
            conn.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    return Database(dsn)


def _run_flow(db: Database) -> dict:
    seed_demo(db)
    engine = InvestigationEngine(db, sleeper=lambda _: None)
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    db.create_run(
        {
            "id": run_id,
            "incident_id": "inc-001",
            "status": "QUEUED",
            "current_step": "queued",
            "started_at": "now",
        }
    )
    engine.run(run_id)
    evidence = db.list_evidence("inc-001", run_id)
    return {
        "run_status": db.get_run(run_id)["status"],
        "evidence_count": len(evidence),
        "chain_ok": all(
            current["previous_hash"] == previous["hash"]
            for previous, current in zip(evidence, evidence[1:])
        ),
        "genesis": evidence[0]["previous_hash"] if evidence else None,
        "timeline_kinds": sorted({item["kind"] for item in db.list_timeline("inc-001", run_id)}),
        "actions": [(item["state"] if "state" in item else item["status"]) for item in db.list_actions("inc-001")],
        "decisions": len(db.list_policy_decisions("inc-001", run_id)),
        "diagnosis_present": bool(db.get_run(run_id)["diagnosis"]),
    }


def test_dialect_detection():
    assert dialect_for("postgresql://u:p@h/db").name == "postgres"
    assert dialect_for("postgres://u:p@h/db").name == "postgres"
    assert dialect_for("./data/x.db").name == "sqlite"
    assert isinstance(dialect_for("postgresql://x"), PostgresDialect)
    assert isinstance(dialect_for("x.db"), SqliteDialect)


def test_upsert_translation_is_a_real_upsert():
    sql = "INSERT OR REPLACE INTO incidents (id,title,updated_at) VALUES (?,?,?)"

    translated = PostgresDialect("postgresql://x").translate(sql)

    assert translated == (
        "INSERT INTO incidents (id, title, updated_at) VALUES (%s,%s,%s) "
        "ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, updated_at = EXCLUDED.updated_at"
    )
    # ``id`` must not be reassigned on conflict.
    assert "id = EXCLUDED.id" not in translated


def test_plain_insert_is_not_turned_into_an_upsert():
    """Only ``INSERT OR REPLACE`` may overwrite; an ordinary insert must still fail."""

    sql = "INSERT INTO incidents (id,title) VALUES (?,?)"

    translated = PostgresDialect("postgresql://x").translate(sql)

    assert "ON CONFLICT" not in translated


def test_autoincrement_and_placeholders_translate():
    ddl = "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)"

    translated = PostgresDialect("postgresql://x").translate(ddl)

    assert "BIGSERIAL PRIMARY KEY" in translated
    assert "AUTOINCREMENT" not in translated
    assert PostgresDialect("postgresql://x").translate("SELECT ?") == "SELECT %s"


def test_upsert_sql_helper_matches_the_translation():
    helper = upsert_sql("incidents", ["id", "title", "updated_at"], "(%s,%s,%s)")
    translated = PostgresDialect("postgresql://x").translate(
        "INSERT OR REPLACE INTO incidents (id,title,updated_at) VALUES (?,?,?)"
    )

    assert helper == translated


def test_sqlite_still_works_after_the_seam(tmp_path: Path):
    db = Database(tmp_path / "seam.db")
    seed_demo(db)
    first = db.get_incident("inc-001")
    assert first is not None

    # Re-inserting the same incident must replace, not raise.
    db.insert_incident(dict(first, title="Replaced title"))
    assert db.get_incident("inc-001")["title"] == "Replaced title"


def test_postgres_matches_sqlite_on_the_domain_flow(tmp_path: Path):
    """The whole point of the seam: same flow, same observable outcome."""

    sqlite_db = Database(tmp_path / "parity.db")
    sqlite_result = _run_flow(sqlite_db)

    pg_db = _fresh_postgres(_dsn())
    pg_result = _run_flow(pg_db)

    assert pg_result["chain_ok"] is True
    assert pg_result["genesis"] == "GENESIS"
    for key in ("run_status", "evidence_count", "timeline_kinds", "actions", "decisions", "diagnosis_present"):
        assert pg_result[key] == sqlite_result[key], key


def test_postgres_survives_a_reconnect(tmp_path: Path):
    """Durability is the reason to move off SQLite, so read it back from a new handle."""

    dsn = _dsn()
    _fresh_postgres(dsn)
    first = Database(dsn)
    seed_demo(first)
    run_id = "run-reconnect"
    first.create_run(
        {"id": run_id, "incident_id": "inc-001", "status": "QUEUED", "current_step": "queued", "started_at": "now"}
    )
    InvestigationEngine(first, sleeper=lambda _: None).run(run_id)
    count = len(first.list_evidence("inc-001", run_id))

    second = Database(dsn)

    assert len(second.list_evidence("inc-001", run_id)) == count
    assert second.get_run(run_id)["status"] == "AWAITING_APPROVAL"


def test_postgres_enforces_the_foreign_key():
    """``PRAGMA foreign_keys`` has no Postgres twin because Postgres always enforces it."""

    dsn = _dsn()
    psycopg = pytest.importorskip("psycopg")
    _fresh_postgres(dsn)
    Database(dsn)

    with psycopg.connect(dsn) as conn:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(
                "INSERT INTO runs (id, incident_id, status, current_step, started_at) "
                "VALUES ('r1','missing','QUEUED','queued','now')"
            )
