"""SQL dialect seam for the event store.

``Database`` was written against SQLite and documented as "the SQL seam is
intentionally easy to replace with Postgres". This module makes that true without
touching the thirty-odd call sites: every statement keeps its SQLite spelling, and a
dialect translates it on the way out.

What a dialect owns:

* **placeholders** — SQLite ``?`` vs Postgres ``%s``;
* **upsert** — ``INSERT OR REPLACE`` has no Postgres equivalent, so it becomes
  ``INSERT ... ON CONFLICT (id) DO UPDATE SET ...`` with the column list read from the
  statement itself;
* **schema** — ``INTEGER PRIMARY KEY AUTOINCREMENT`` and a Postgres identity column
  differ, and the schema is one string for both engines;
* **introspection** — ``PRAGMA table_info`` vs ``information_schema.columns``.

Translation is deliberately narrow. A construct not listed above fails loudly in the
Postgres test run instead of quietly doing the wrong thing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

# ``INSERT OR REPLACE INTO <table> (<cols>) VALUES (<values>)`` -> a full upsert.
# Matched as one pattern on purpose: rewriting the prefix first and then looking for
# ``INSERT INTO ... VALUES`` would also convert ordinary inserts that must fail on a
# duplicate key rather than overwrite.
_UPSERT = re.compile(
    r"INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)\s*\(([^)]*)\)\s*VALUES\s*(\([^)]*\))",
    re.IGNORECASE,
)
_AUTOINCREMENT = re.compile(
    r"(\w+)\s+INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT",
    re.IGNORECASE,
)


def upsert_sql(table: str, columns: Iterable[str], values: str, placeholder: str = "%s") -> str:
    """Portable form of ``INSERT OR REPLACE`` for an explicit column list."""

    names = list(columns)
    assignments = ", ".join(f"{name} = EXCLUDED.{name}" for name in names if name.lower() != "id")
    action = f"DO UPDATE SET {assignments}" if assignments else "DO NOTHING"
    listed = ", ".join(names)
    return (
        f"INSERT INTO {table} ({listed}) VALUES {values} "
        f"ON CONFLICT (id) {action}"
    )


def _split_columns(raw: str) -> list[str]:
    return [column.strip() for column in raw.split(",") if column.strip()]


def _statements(sql: str) -> list[str]:
    """Split a DDL script into statements, ignoring empty fragments."""

    return [part.strip() for part in sql.split(";") if part.strip()]


@dataclass(frozen=True)
class PostgresDialect:
    dsn: str

    name = "postgres"

    def connect(self) -> Any:
        import psycopg
        from psycopg.rows import dict_row

        # ``foreign_keys`` is always enforced in Postgres, so there is no pragma to set.
        return psycopg.connect(self.dsn, row_factory=dict_row, autocommit=False)

    def translate(self, sql: str) -> str:
        def to_upsert(match: re.Match[str]) -> str:
            return upsert_sql(
                match.group(1), _split_columns(match.group(2)), match.group(3), "%s"
            )

        text = _UPSERT.sub(to_upsert, sql)
        text = _AUTOINCREMENT.sub(lambda match: f"{match.group(1)} BIGSERIAL PRIMARY KEY", text)
        # ``?`` never appears inside a quoted literal in the statements this store
        # issues; if that changes, the Postgres run fails on a syntax error.
        return text.replace("?", "%s")

    # Advisory lock key for schema bootstrap. Any constant works as long as every process
    # in the deployment uses the same one.
    SCHEMA_LOCK_KEY = 0x53580F1A

    def acquire_schema_lock(self, conn: Any) -> None:
        inner = getattr(conn, "_inner", conn)
        with inner.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", (self.SCHEMA_LOCK_KEY,))

    def release_schema_lock(self, conn: Any) -> None:
        inner = getattr(conn, "_inner", conn)
        try:
            with inner.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", (self.SCHEMA_LOCK_KEY,))
        except Exception:  # pragma: no cover - connection already gone
            # The lock dies with the session anyway, so a failed unlock is not fatal.
            pass

    def bootstrap(self, conn: Any, schema: str) -> None:
        """Execute the DDL. The caller holds the schema lock (see ``acquire_schema_lock``).

        ``CREATE TABLE IF NOT EXISTS`` is **not** safe under concurrency in Postgres: two
        sessions can both find a table absent and both attempt the creation, and one fails
        with ``duplicate key value violates unique constraint "pg_type_typname_nsp_index"``.
        That is exactly what happened when the API and the worker containers started at the
        same moment — the worker crashed on boot and only came up on its restart policy.

        The same race applies to ``ALTER TABLE ... ADD COLUMN`` in the migration block, which
        is why the lock covers the whole of ``init_schema`` rather than just this method.
        """

        inner = getattr(conn, "_inner", conn)
        with inner.cursor() as cursor:
            for statement in _statements(self.translate(schema)):
                cursor.execute(statement)

    def table_columns(self, conn: Any, table: str) -> set[str]:
        inner = getattr(conn, "_inner", conn)
        with inner.cursor() as cursor:
            cursor.execute(
                "SELECT column_name AS name FROM information_schema.columns "
                "WHERE table_name = %s",
                (table,),
            )
            return {str(row["name"]) for row in cursor.fetchall()}

    def insert_id(self, conn: Any, sql: str, params: Any) -> int:
        """Postgres has no ``lastrowid``; it returns the identity from ``RETURNING``."""

        inner = getattr(conn, "_inner", conn)
        with inner.cursor() as cursor:
            cursor.execute(self.translate(sql) + " RETURNING id", params)
            row = cursor.fetchone()
        return int(row["id"] if isinstance(row, dict) else row[0])


@dataclass(frozen=True)
class SqliteDialect:
    path: Any

    name = "sqlite"

    def connect(self) -> Any:
        import sqlite3

        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def translate(self, sql: str) -> str:
        return sql

    def acquire_schema_lock(self, conn: Any) -> None:
        """No-op for SQLite.

        SQLite runs as a single writer here (the queue, the pool and the worker all assume
        one process), and the in-process lock already serialises bootstrap. Pretending to hold
        a cross-process lock would be worse than admitting there is none.
        """

    def release_schema_lock(self, conn: Any) -> None:
        pass

    def bootstrap(self, conn: Any, schema: str) -> None:
        inner = getattr(conn, "_inner", conn)
        inner.executescript(schema)

    def table_columns(self, conn: Any, table: str) -> set[str]:
        inner = getattr(conn, "_inner", conn)
        rows = inner.execute(f"PRAGMA table_info({table})").fetchall()
        return {str(row[1]) for row in rows}

    def insert_id(self, conn: Any, sql: str, params: Any) -> int:
        inner = getattr(conn, "_inner", conn)
        cursor = inner.execute(sql, params)
        return int(cursor.lastrowid)


def dialect_for(path_or_dsn: str) -> PostgresDialect | SqliteDialect:
    """Pick a dialect from a DSN or a file path.

    A value that *looks like* a DSN but is malformed raises rather than falling back to
    SQLite. That distinction is not pedantry: ``Path("postgresql://host/db")`` collapses the
    ``//`` and yields ``postgresql:/host/db``, which a lenient check would treat as a relative
    file path. The deployment then runs on SQLite — one private database per container — while
    every health endpoint reports success, and the API and worker disagree about the queue.
    Failing loudly at startup is the only safe behaviour.
    """

    text = str(path_or_dsn)
    lowered = text.lower()
    if lowered.startswith(("postgresql://", "postgres://")):
        return PostgresDialect(text)
    if lowered.startswith(("postgresql:", "postgres:")):
        raise ValueError(
            "malformed Postgres DSN: expected 'postgresql://user:pass@host:port/db', got "
            f"{text!r}. A single slash means the value passed through path normalisation, "
            "which would silently fall back to SQLite."
        )
    if "://" in text:
        raise ValueError(f"unsupported database URL scheme: {text.split('://', 1)[0]}://")
    return SqliteDialect(text)


class TranslatingConnection:
    """Connection proxy that translates every statement on the way through.

    ``Database`` issues ``conn.execute("... ?", params)`` in thirty-odd places. Rather
    than rewrite each one, the proxy translates there: one seam instead of many edits,
    and a call site cannot forget to translate. ``sqlite`` translation is the identity,
    so the same proxy wraps both engines.
    """

    def __init__(self, inner: Any, dialect: PostgresDialect | SqliteDialect):
        self._inner = inner
        self._dialect = dialect

    def execute(self, sql: str, params: Any = ()) -> Any:
        return self._inner.execute(self._dialect.translate(sql), params)

    def executemany(self, sql: str, seq: Any) -> Any:
        return self._inner.executemany(self._dialect.translate(sql), seq)

    def cursor(self) -> Any:
        return self._inner.cursor()

    def commit(self) -> None:
        self._inner.commit()

    def rollback(self) -> None:
        self._inner.rollback()

    def close(self) -> None:
        self._inner.close()

    def __enter__(self) -> "TranslatingConnection":
        self._inner.__enter__()
        return self

    def __exit__(self, *exc: Any) -> Any:
        return self._inner.__exit__(*exc)
