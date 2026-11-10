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

    def bootstrap(self, conn: Any, schema: str) -> None:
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
    """Pick a dialect from a DSN or a file path."""

    text = str(path_or_dsn)
    if text.startswith(("postgresql://", "postgres://")):
        return PostgresDialect(text)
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
