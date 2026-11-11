from __future__ import annotations

import json
import hashlib
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .db_dialect import TranslatingConnection, dialect_for
from .db_pool import ConnectionPool, PooledConnection


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# SQLSTATE and sqlite code for a unique-constraint violation. Both engines report the same
# condition differently, and the caller only needs to know "somebody else won".
_UNIQUE_SQLSTATES = {"23505"}
_SQLITE_UNIQUE = 2067


def _is_unique_violation(exc: BaseException) -> bool:
    if str(getattr(exc, "sqlstate", "")) in _UNIQUE_SQLSTATES:
        return True
    if str(getattr(exc, "pgcode", "")) in _UNIQUE_SQLSTATES:
        return True
    if getattr(exc, "sqlite_errorcode", None) == _SQLITE_UNIQUE:
        return True
    # sqlite3.IntegrityError covers it without the extended code (older Pythons).
    return isinstance(exc, sqlite3.IntegrityError) and "unique" in str(exc).lower()


DEFAULT_TENANT_ID = "ten-default"

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    service TEXT NOT NULL,
    severity TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    source TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL REFERENCES incidents(id),
    status TEXT NOT NULL,
    current_step TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    diagnosis TEXT,
    confidence REAL,
    error TEXT
);
CREATE TABLE IF NOT EXISTS timeline (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id TEXT NOT NULL REFERENCES incidents(id),
    run_id TEXT REFERENCES runs(id),
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id TEXT NOT NULL REFERENCES incidents(id),
    run_id TEXT REFERENCES runs(id),
    source TEXT NOT NULL,
    claim TEXT NOT NULL,
    detail TEXT NOT NULL,
    confidence REAL NOT NULL,
    hash TEXT NOT NULL,
    previous_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS actions (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL REFERENCES incidents(id),
    run_id TEXT REFERENCES runs(id),
    label TEXT NOT NULL,
    description TEXT NOT NULL,
    risk TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE TABLE IF NOT EXISTS action_approvals (
    id TEXT PRIMARY KEY,
    action_id TEXT NOT NULL,
    approver TEXT NOT NULL,
    decision TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (action_id, approver)
);
CREATE TABLE IF NOT EXISTS action_executions (
    action_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    executor TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    result_json TEXT NOT NULL DEFAULT '{}',
    rolled_back_at TEXT
);
CREATE TABLE IF NOT EXISTS runbooks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    service TEXT NOT NULL,
    body TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT 'current',
    status TEXT NOT NULL DEFAULT 'active',
    source_type TEXT NOT NULL DEFAULT 'runbook'
);
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    service TEXT,
    status TEXT NOT NULL,
    source_event TEXT NOT NULL,
    effective_at TEXT NOT NULL,
    confidence REAL NOT NULL,
    supersedes_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    tombstoned_at TEXT
);
CREATE TABLE IF NOT EXISTS policy_decisions (
    id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL REFERENCES incidents(id),
    run_id TEXT REFERENCES runs(id),
    state_hash TEXT NOT NULL,
    state_json TEXT NOT NULL,
    candidate_actions_json TEXT NOT NULL,
    chosen_action TEXT NOT NULL,
    observation_ids_json TEXT NOT NULL,
    policy_name TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    latency_ms REAL NOT NULL DEFAULT 0,
    token_cost REAL NOT NULL DEFAULT 0,
    reward REAL NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    outcome_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS idempotency_keys (
    key TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    state TEXT NOT NULL,
    response_json TEXT,
    claimed_at TEXT NOT NULL,
    claim_expires_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS runs_one_active_per_incident
    ON runs (incident_id)
    WHERE status IN ('QUEUED', 'RUNNING');
CREATE TABLE IF NOT EXISTS run_queue (
    run_id TEXT PRIMARY KEY REFERENCES runs(id),
    incident_id TEXT NOT NULL REFERENCES incidents(id),
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    worker_id TEXT,
    available_at TEXT NOT NULL,
    enqueued_at TEXT NOT NULL,
    claimed_at TEXT,
    lease_expires_at TEXT,
    completed_at TEXT,
    last_error TEXT
);
CREATE INDEX IF NOT EXISTS run_queue_claimable
    ON run_queue (state, available_at);
CREATE TABLE IF NOT EXISTS tenants (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
    key_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id),
    role TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    secret_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
"""


class Database:
    """Small durable event store.

    The constructor takes either a file path (SQLite) or a ``postgresql://`` DSN.
    Statements keep their SQLite spelling everywhere below; ``Dialect`` translates them
    for Postgres, so the domain layer does not branch on the engine.
    """

    def __init__(self, path: str | Path, *, pool_size: int = 8):
        self.dialect = dialect_for(str(path))
        self.path = Path(path) if self.dialect.name == "sqlite" else str(path)
        if self.dialect.name == "sqlite":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        # Only Postgres is pooled. A SQLite connection is a local file handle, so the
        # pool would add locking for no gain, and sqlite3 depends on per-connection
        # pragmas and thread affinity that a shared pool complicates.
        self.pool = (
            ConnectionPool(self.dialect.connect, max_size=pool_size)
            if self.dialect.name == "postgres"
            else None
        )
        # SQLite needs a process lock, and Postgres keeps it too: measured on the
        # concurrency suite, removing it made wall time worse (16.65s -> 44.61s on eight
        # threads doing tiny statements), because the threads then contend inside the
        # server rather than queue in the process. Those queries are not what a worker
        # loop spends its time on, so the micro-benchmark cannot settle the question.
        # ``NullLock`` exists for whoever benchmarks real work.
        self._lock: Any = threading.RLock()
        self.init_schema()

    def connect(self) -> Any:
        if self.pool is None:
            return TranslatingConnection(self.dialect.connect(), self.dialect)
        return PooledConnection(self.pool.borrow(), self.pool, self.dialect)

    def _sql(self, sql: str) -> str:
        return self.dialect.translate(sql)

    def init_schema(self) -> None:
        """Create or migrate the schema exactly once across processes.

        The whole block runs under a cross-process advisory lock on Postgres, because **both**
        halves race under concurrent startup: ``CREATE TABLE IF NOT EXISTS`` can fail with a
        ``pg_type`` unique violation, and two processes that both see a missing column both
        issue ``ALTER TABLE ... ADD COLUMN`` and one fails with "column already exists".
        Neither is caught by ``IF NOT EXISTS``.

        This was not theoretical: the API and worker containers start together, and the worker
        crashed on boot before it came up on its restart policy.
        """

        with self._lock, self.connect() as conn:
            self.dialect.acquire_schema_lock(conn)
            try:
                self.dialect.bootstrap(conn, SCHEMA)
                self._migrate(conn)
                # Commit **before** releasing the lock. Releasing first let a second process
                # acquire the lock while this one's DDL was still uncommitted: it could not
                # see the new tables, tried to create them again, and lost on the
                # ``pg_type_typname_nsp_index`` unique constraint the moment this commit
                # landed. The lock only works if the work is visible before it is handed over.
                conn.commit()
            finally:
                self.dialect.release_schema_lock(conn)

    def _migrate(self, conn: Any) -> None:
        """Idempotent additive migrations. Caller holds the schema lock."""

        # Keep existing demo databases compatible with the richer citation catalog.
        # ALTER TABLE is safe here because each column has a non-null default and the
        # migration is idempotent.
        columns = self.dialect.table_columns(conn, "runbooks")
        for name, definition in (
            ("version", "TEXT NOT NULL DEFAULT 'current'"),
            ("status", "TEXT NOT NULL DEFAULT 'active'"),
            ("source_type", "TEXT NOT NULL DEFAULT 'runbook'"),
        ):
            if name not in columns:
                conn.execute(self._sql(f"ALTER TABLE runbooks ADD COLUMN {name} {definition}"))
        evidence_columns = self.dialect.table_columns(conn, "evidence")
        if "metadata_json" not in evidence_columns:
            conn.execute(
                self._sql("ALTER TABLE evidence ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'")
            )
        # Tenancy arrived after the first databases existed, so incidents and memories
        # gain a tenant column with a default rather than requiring a migration step.
        # The default names the built-in tenant that demo data belongs to; anything
        # created through the API must set it explicitly.
        for table in ("incidents", "memories"):
            columns = self.dialect.table_columns(conn, table)
            if "tenant_id" not in columns:
                conn.execute(
                    self._sql(
                        f"ALTER TABLE {table} ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'ten-default'"
                    )
                )
        # ``kind`` makes an action machine-readable. Before it, only a free-text label existed,
        # so "is this action allowed to run" could not be answered by anything but a string
        # comparison. ``unknown`` is deliberately not executable.
        action_columns = self.dialect.table_columns(conn, "actions")
        if "kind" not in action_columns:
            conn.execute(
                self._sql("ALTER TABLE actions ADD COLUMN kind TEXT NOT NULL DEFAULT 'unknown'")
            )
    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row else None

    def execute(self, sql: str, params: Iterable[Any] = ()) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(sql, tuple(params))

    def insert_incident(self, incident: dict[str, Any]) -> None:
        now = incident.get("created_at", utc_now())
        with self._lock, self.connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO incidents
                (id,title,service,severity,status,summary,source,payload_json,tenant_id,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    incident["id"], incident["title"], incident["service"], incident["severity"],
                    incident.get("status", "OPEN"), incident["summary"], incident.get("source", "webhook"),
                    self._json(incident.get("payload", {})),
                    incident.get("tenant_id", DEFAULT_TENANT_ID), now, incident.get("updated_at", now),
                ),
            )

    def list_incidents(self) -> list[dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute("SELECT * FROM incidents ORDER BY updated_at DESC").fetchall()
        return [self._decode_incident(dict(row)) for row in rows]

    def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        return self._decode_incident(dict(row)) if row else None

    @staticmethod
    def _decode_incident(item: dict[str, Any]) -> dict[str, Any]:
        item["payload"] = json.loads(item.pop("payload_json"))
        return item

    def update_incident(self, incident_id: str, **fields: Any) -> None:
        fields["updated_at"] = utc_now()
        assignments = ", ".join(f"{key} = ?" for key in fields)
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE incidents SET {assignments} WHERE id = ?", (*fields.values(), incident_id))

    def create_run(self, run: dict[str, Any]) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(
                """INSERT INTO runs (id,incident_id,status,current_step,started_at)
                VALUES (?,?,?,?,?)""",
                (run["id"], run["incident_id"], run["status"], run["current_step"], run["started_at"]),
            )

    def create_run_if_idle(self, run: dict[str, Any]) -> bool:
        """Create a run only when the incident has no active one.

        Two concurrent ``investigate`` calls used to start two FSM walks over the same
        incident, each appending to the same hash chain. The partial unique index on
        ``runs(incident_id)`` is the real arbiter; the ``WHERE NOT EXISTS`` guard only
        avoids a pointless exception in the common case. Both are needed: without the
        guard, correct callers would pay for an exception; without the index, two workers
        can interleave the check and both insert.
        """

        statement = """INSERT INTO runs (id,incident_id,status,current_step,started_at)
                SELECT ?,?,?,?,?
                WHERE NOT EXISTS (
                    SELECT 1 FROM runs
                    WHERE incident_id = ? AND status IN ('QUEUED','RUNNING')
                )"""
        params = (
            run["id"],
            run["incident_id"],
            run["status"],
            run["current_step"],
            run["started_at"],
            run["incident_id"],
        )
        try:
            with self._lock, self.connect() as conn:
                cursor = conn.execute(statement, params)
                return cursor.rowcount == 1
        except Exception as exc:
            # Postgres raises here when the index wins the race the guard did not see.
            # Any other failure is a real error and must propagate.
            if _is_unique_violation(exc):
                return False
            raise

    def update_run(self, run_id: str, **fields: Any) -> None:
        assignments = ", ".join(f"{key} = ?" for key in fields)
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE runs SET {assignments} WHERE id = ?", (*fields.values(), run_id))

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return self._row(row)

    def list_runs(self, incident_id: str) -> list[dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute("SELECT * FROM runs WHERE incident_id = ? ORDER BY started_at DESC", (incident_id,)).fetchall()
        return [dict(row) for row in rows]

    def add_timeline(self, incident_id: str, kind: str, message: str, metadata: dict[str, Any] | None = None, run_id: str | None = None) -> dict[str, Any]:
        created_at = utc_now()
        with self._lock, self.connect() as conn:
            item_id = self.dialect.insert_id(
                conn,
                """INSERT INTO timeline (incident_id,run_id,kind,message,metadata_json,created_at)
                VALUES (?,?,?,?,?,?)""",
                (incident_id, run_id, kind, message, self._json(metadata or {}), created_at),
            )
        return {"id": item_id, "incident_id": incident_id, "run_id": run_id, "kind": kind, "message": message, "metadata": metadata or {}, "created_at": created_at}

    def list_timeline(self, incident_id: str, run_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM timeline WHERE incident_id = ?"
        params: list[Any] = [incident_id]
        if run_id:
            query += " AND run_id = ?"
            params.append(run_id)
        query += " ORDER BY id"
        with self._lock, self.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["metadata"] = json.loads(item.pop("metadata_json"))
            result.append(item)
        return result

    def add_policy_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        """Persist one read-only observation-selection decision for replay."""
        with self._lock, self.connect() as conn:
            conn.execute(
                """INSERT INTO policy_decisions
                (id, incident_id, run_id, state_hash, state_json,
                 candidate_actions_json, chosen_action, observation_ids_json,
                 policy_name, policy_version, latency_ms, token_cost, reward,
                 done, outcome_json, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    decision["id"], decision["incident_id"], decision.get("run_id"),
                    decision["state_hash"], self._json(decision["state_json"]),
                    self._json(decision.get("candidate_actions", [])), decision["chosen_action"],
                    self._json(decision.get("observation_ids", [])), decision["policy_name"],
                    decision["policy_version"], float(decision.get("latency_ms", 0)),
                    float(decision.get("token_cost", 0)), float(decision.get("reward", 0)),
                    int(bool(decision.get("done", False))), self._json(decision.get("outcome", {})),
                    decision["created_at"],
                ),
            )
        return dict(decision)

    def update_policy_decision(self, decision_id: str, **fields: Any) -> dict[str, Any] | None:
        """Update terminal reward/outcome fields after an investigation completes."""
        json_fields = {"state_json", "candidate_actions", "observation_ids", "outcome"}
        assignments: list[str] = []
        values: list[Any] = []
        for key, value in fields.items():
            column = {"candidate_actions": "candidate_actions_json", "observation_ids": "observation_ids_json", "state_json": "state_json", "outcome": "outcome_json"}.get(key, key)
            if key in json_fields:
                value = self._json(value)
            if key == "done":
                value = int(bool(value))
            assignments.append(f"{column} = ?")
            values.append(value)
        if not assignments:
            return self.get_policy_decision(decision_id)
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE policy_decisions SET {', '.join(assignments)} WHERE id = ?", (*values, decision_id))
            row = conn.execute("SELECT * FROM policy_decisions WHERE id = ?", (decision_id,)).fetchone()
        return self._decode_policy_decision(row)

    def get_policy_decision(self, decision_id: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM policy_decisions WHERE id = ?", (decision_id,)).fetchone()
        return self._decode_policy_decision(row)

    def list_policy_decisions(self, incident_id: str | None = None, run_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM policy_decisions WHERE 1 = 1"
        params: list[Any] = []
        if incident_id:
            query += " AND incident_id = ?"
            params.append(incident_id)
        if run_id:
            query += " AND run_id = ?"
            params.append(run_id)
        query += " ORDER BY created_at, id"
        with self._lock, self.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._decode_policy_decision(row) for row in rows]

    @staticmethod
    def _decode_policy_decision(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        item = dict(row)
        item["state_json"] = json.loads(item.pop("state_json"))
        item["candidate_actions"] = json.loads(item.pop("candidate_actions_json"))
        item["observation_ids"] = json.loads(item.pop("observation_ids_json"))
        item["outcome"] = json.loads(item.pop("outcome_json"))
        item["done"] = bool(item["done"])
        return item

    def add_evidence(self, evidence: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self.connect() as conn:
            evidence_id = self.dialect.insert_id(
                conn,
                """INSERT INTO evidence (incident_id,run_id,source,claim,detail,confidence,hash,previous_hash,created_at,metadata_json)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (evidence["incident_id"], evidence.get("run_id"), evidence["source"], evidence["claim"], evidence["detail"], evidence["confidence"], evidence["hash"], evidence["previous_hash"], evidence["created_at"], json.dumps(evidence.get("metadata", {}), ensure_ascii=False, sort_keys=True)),
            )
            evidence = {**evidence, "id": evidence_id}
        return evidence

    def list_evidence(self, incident_id: str, run_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM evidence WHERE incident_id = ?"
        params: list[Any] = [incident_id]
        if run_id:
            query += " AND run_id = ?"
            params.append(run_id)
        query += " ORDER BY id"
        with self._lock, self.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        items = [dict(row) for row in rows]
        for item in items:
            item["metadata"] = json.loads(item.pop("metadata_json", "{}"))
        return items

    def verify_evidence_chain(self, incident_id: str) -> dict[str, Any]:
        chain = self.list_evidence(incident_id)
        expected = "GENESIS"
        for item in chain:
            if item["previous_hash"] != expected:
                return {"valid": False, "checked": len(chain), "broken_at": item["id"], "reason": "previous hash mismatch"}
            payload = {
                "incident_id": item["incident_id"],
                "source": item["source"],
                "claim": item["claim"],
                "detail": item["detail"],
                "confidence": item["confidence"],
                "previous_hash": item["previous_hash"],
                "created_at": item["created_at"],
            }
            if item["run_id"] is not None:
                payload["run_id"] = item["run_id"]
            if item["metadata"]:
                payload["metadata"] = item["metadata"]
            digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
            if item["hash"] != digest:
                return {"valid": False, "checked": len(chain), "broken_at": item["id"], "reason": "content hash mismatch"}
            expected = item["hash"]
        return {"valid": True, "checked": len(chain), "head": expected}

    def add_action(self, action: dict[str, Any]) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO actions (id,incident_id,run_id,label,description,risk,status,created_at,decided_at,kind)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (action["id"], action["incident_id"], action.get("run_id"), action["label"], action["description"], action["risk"], action.get("status", "PENDING"), action["created_at"], action.get("decided_at"), action.get("kind", "unknown")),
            )

    def list_actions(self, incident_id: str) -> list[dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute("SELECT * FROM actions WHERE incident_id = ? ORDER BY created_at", (incident_id,)).fetchall()
        return [dict(row) for row in rows]

    def get_action(self, action_id: str) -> dict[str, Any] | None:
        """Read an action without changing it, so authorization can run first."""

        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone()
        return self._row(row)

    def decide_action(self, action_id: str, status: str) -> dict[str, Any] | None:
        now = utc_now()
        with self._lock, self.connect() as conn:
            conn.execute("UPDATE actions SET status = ?, decided_at = ? WHERE id = ?", (status, now, action_id))
            row = conn.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone()
        return self._row(row)

    def update_action_status(self, action_id: str, status: str) -> dict[str, Any] | None:
        """Change only the status, leaving the human decision timestamp untouched.

        ``decide_action`` records a decision; execution and rollback are not decisions, and
        overwriting ``decided_at`` with an execution time would destroy the audit trail.
        """

        with self._lock, self.connect() as conn:
            conn.execute("UPDATE actions SET status = ? WHERE id = ?", (status, action_id))
            row = conn.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone()
        return self._row(row)

    def add_runbook(self, runbook: dict[str, Any]) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO runbooks
                (id,title,service,body,tags_json,version,status,source_type)
                VALUES (?,?,?,?,?,?,?,?)""",
                (
                    runbook["id"], runbook["title"], runbook["service"], runbook["body"],
                    self._json(runbook.get("tags", [])), runbook.get("version", "current"),
                    runbook.get("status", "active"), runbook.get("source_type", "runbook"),
                ),
            )

    def list_runbooks(self) -> list[dict[str, Any]]:
        with self._lock, self.connect() as conn:
            rows = conn.execute("SELECT * FROM runbooks ORDER BY title").fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["tags"] = json.loads(item.pop("tags_json"))
            result.append(item)
        return result

    def create_memory(self, memory: dict[str, Any]) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(
                """INSERT INTO memories
                (id,content,service,status,source_event,effective_at,confidence,supersedes_id,created_at,updated_at,tombstoned_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (memory["id"], memory["content"], memory.get("service"), memory["status"], memory["source_event"], memory["effective_at"], memory["confidence"], memory.get("supersedes_id"), memory["created_at"], memory["updated_at"], memory.get("tombstoned_at")),
            )

    def get_memory(self, memory_id: str) -> dict[str, Any] | None:
        with self._lock, self.connect() as conn:
            row = conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        return self._row(row)

    def list_memories(self, status: str | None = None, service: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM memories WHERE 1 = 1"
        params: list[Any] = []
        if status:
            query += " AND status = ?"
            params.append(status)
        if service:
            query += " AND (service = ? OR service IS NULL)"
            params.append(service)
        query += " ORDER BY effective_at DESC, created_at DESC"
        with self._lock, self.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def update_memory_status(self, memory_id: str, status: str) -> dict[str, Any]:
        now = utc_now()
        tombstoned_at = now if status == "tombstone" else None
        with self._lock, self.connect() as conn:
            conn.execute("UPDATE memories SET status = ?, updated_at = ?, tombstoned_at = ? WHERE id = ?", (status, now, tombstoned_at, memory_id))
            row = conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        if not row:
            raise KeyError(memory_id)
        return dict(row)

