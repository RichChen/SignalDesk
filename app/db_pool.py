"""A small connection pool for the Postgres dialect.

``Database.connect()`` used to open a fresh connection per statement, which is correct
and slow: the Postgres concurrency suite spent about two minutes on a handful of
threads, almost all of it in TCP setup. A worker loop would make that worse, so pooling
comes before the queue rather than after it.

The pool is deliberately plain:

* fixed maximum size, blocking acquisition with a timeout;
* no background maintenance thread, no idle reaper — a long-lived process that keeps a
  few connections open is the case this serves;
* a connection that raises while in use is **discarded**, not returned, because a
  connection in an unknown transaction state is a bug factory.

Why not ``psycopg_pool``: it is not a dependency of this project, and adding one for
forty lines of well-tested code would make the install path heavier for the SQLite
default that most users run.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

from .db_dialect import PostgresDialect, SqliteDialect


class PoolExhausted(RuntimeError):
    """No connection became available before the acquire timeout."""


class ConnectionPool:
    """Thread-safe borrow/return of database connections."""

    def __init__(
        self,
        factory: Callable[[], Any],
        *,
        max_size: int = 8,
        acquire_timeout: float = 10.0,
    ):
        if max_size < 1:
            raise ValueError("max_size must be at least 1")
        self._factory = factory
        self._max_size = max_size
        self._acquire_timeout = acquire_timeout
        self._idle: list[Any] = []
        self._created = 0
        self._lock = threading.Lock()

    @property
    def created(self) -> int:
        return self._created

    @property
    def idle(self) -> int:
        with self._lock:
            return len(self._idle)

    def borrow(self) -> Any:
        """Get a connection, creating one if the pool has room."""

        deadline = time.monotonic() + self._acquire_timeout
        while True:
            with self._lock:
                if self._idle:
                    return self._idle.pop()
                if self._created < self._max_size:
                    self._created += 1
                    break
            if time.monotonic() >= deadline:
                raise PoolExhausted(
                    f"no connection available within {self._acquire_timeout}s "
                    f"(max_size={self._max_size})"
                )
            time.sleep(0.005)

        try:
            return self._factory()
        except BaseException:
            # The slot was reserved but no connection exists, so give it back or the pool
            # permanently believes it has one more connection than it does.
            with self._lock:
                self._created -= 1
            raise

    def give_back(self, connection: Any, *, healthy: bool) -> None:
        """Return a connection, or drop it when its state is unknown."""

        if healthy:
            with self._lock:
                self._idle.append(connection)
                return
        try:
            connection.close()
        except Exception:  # pragma: no cover - closing a broken socket can raise
            pass
        with self._lock:
            self._created -= 1

    def close(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
            self._created -= len(idle)
        for connection in idle:
            try:
                connection.close()
            except Exception:  # pragma: no cover
                pass


class NullLock:
    """A context manager that does nothing.

    ``Database`` serialises every operation behind an ``RLock`` because SQLite needs it.
    Postgres does not: correctness there comes from unique indexes and single-statement
    upserts, and a process-wide lock would make a worker loop run one query at a time.
    Using this for Postgres is what lets the pool actually help.
    """

    def __enter__(self) -> "NullLock":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


class PooledConnection:
    """A borrowed connection that commits or rolls back and returns itself.

    ``Database`` uses ``with self.connect() as conn`` everywhere, so the wrapper has to
    behave like a connection context manager while actually lending to a pool. The
    difference from a raw connection matters: a raw one **closes** on exit, this one
    releases, and a raised exception marks the connection unhealthy instead of returning
    a half-open transaction to the next caller.
    """

    def __init__(self, inner: Any, pool: ConnectionPool, dialect: PostgresDialect | SqliteDialect):
        self._inner = inner
        self._pool = pool
        self._dialect = dialect
        self._finished = False

    # -- statement API -----------------------------------------------------
    def execute(self, sql: str, params: Any = ()) -> Any:
        return self._inner.execute(self._dialect.translate(sql), params)

    def executemany(self, sql: str, seq: Any) -> Any:
        return self._inner.executemany(self._dialect.translate(sql), seq)

    def cursor(self) -> Any:
        return self._inner.cursor()

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self) -> "PooledConnection":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        if self._finished:
            return False
        self._finished = True
        healthy = exc_type is None
        try:
            if healthy:
                self._inner.commit()
            else:
                self._inner.rollback()
        except Exception:
            self._pool.give_back(self._inner, healthy=False)
            if exc_type is None:
                raise  # A failed commit must reach the caller.
            return False  # Preserve the original exception if rollback also failed.
        self._pool.give_back(self._inner, healthy=healthy)
        return False

    def close(self) -> None:
        """Release instead of closing: a caller that closes must not shrink the pool."""

        if not self._finished:
            self.__exit__(None, None, None)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)
