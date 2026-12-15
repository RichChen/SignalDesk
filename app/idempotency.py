"""Idempotency keys for the write-facing endpoints.

Duplicate delivery is the normal case, not the exception: webhooks retry, operators
click twice, a proxy replays a request after a timeout. Before this module every repeat
opened another incident, appended another evidence chain and queued another approval, so
"the same alert arrived twice" looked identical to "two alerts happened".

The contract, in the order the checks run:

1. **Same key, same body, finished** -> replay the stored response. Nothing is written.
2. **Same key, different body** -> reject. Reusing a key for different content is a bug
   at the caller, and silently accepting the second body would make the record lie.
3. **Same key, still in flight** -> reject as in-progress. Retrying faster must not
   produce a second side effect; the caller should poll.
4. **Same key, in flight but the claim expired** -> take the claim over and run. A
   worker that died mid-request must not block the key forever.

Claiming is a single ``INSERT ... ON CONFLICT (key) DO NOTHING`` so the winner is decided
by the database, not by a read-then-write race between workers. On SQLite the process
lock makes it a formality; on Postgres it is the only thing standing between two workers
and two side effects.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .db import Database, utc_now

DEFAULT_LEASE_SECONDS = 60


class IdempotencyConflict(Exception):
    """The key was reused with a different request body."""


class IdempotencyInFlight(Exception):
    """The key is claimed by a request that has not finished yet."""


@dataclass(frozen=True)
class Claim:
    """The outcome of asking for a key.

    ``holder`` is False when somebody else owns the work; in every other respect the
    caller behaves the same, which keeps the endpoint code flat.
    """

    key: str
    holder: bool
    replay: dict[str, Any] | None = None
    token: str | None = None


def request_fingerprint(*, scope: str, body: dict[str, Any]) -> str:
    """Stable hash of what the request means.

    Sorted keys and ``ensure_ascii=False`` so the same payload from two clients hashes
    the same; the scope is included so an incident key and a trace key never collide.
    """

    payload = json.dumps({"scope": scope, "body": body}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def new_key(prefix: str = "idem") -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


def _expiry(seconds: int) -> str:
    moment = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=seconds)
    return moment.isoformat().replace("+00:00", "Z")


def claim(
    db: Database,
    *,
    key: str,
    scope: str,
    body: dict[str, Any],
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> Claim:
    """Try to own ``key``. Raises when the key cannot be legally reused."""

    fingerprint = request_fingerprint(scope=scope, body=body)
    now = utc_now()
    expires = _expiry(lease_seconds)

    claim_token = uuid.uuid4().hex
    with db._lock, db.connect() as conn:
        cursor = conn.execute(
            """INSERT INTO idempotency_keys (key,scope,request_hash,state,claimed_at,claim_expires_at,claim_token)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT (key) DO NOTHING""",
            (key, scope, fingerprint, "claimed", now, expires, claim_token),
        )
        if cursor.rowcount == 1:
            return Claim(key=key, holder=True, token=claim_token)

        row = conn.execute("SELECT * FROM idempotency_keys WHERE key = ?", (key,)).fetchone()
        if row is None:  # pragma: no cover - lost a race with a delete
            raise IdempotencyInFlight(key)

        record = dict(row)
        if record["request_hash"] != fingerprint or record["scope"] != scope:
            raise IdempotencyConflict(
                f"idempotency key {key!r} was already used for a different request"
            )
        if record["state"] == "completed":
            return Claim(key=key, holder=False, replay=json.loads(record["response_json"] or "{}"))
        if record["claim_expires_at"] >= now:
            raise IdempotencyInFlight(
                f"idempotency key {key!r} is still in progress since {record['claimed_at']}"
            )

        # The previous holder's lease expired, which means it died mid-request. Take the
        # claim over, but only if nobody else did it first: the WHERE clause makes this a
        # compare-and-swap rather than a blind overwrite.
        takeover = conn.execute(
            """UPDATE idempotency_keys
            SET claimed_at = ?, claim_expires_at = ?, state = 'claimed', response_json = NULL,
                claim_token = ?
            WHERE key = ? AND claim_expires_at < ?""",
            (now, expires, claim_token, key, now),
        )
        if takeover.rowcount == 1:
            return Claim(key=key, holder=True, token=claim_token)
        raise IdempotencyInFlight(f"idempotency key {key!r} was reclaimed concurrently")


def complete(db: Database, *, key: str, response: dict[str, Any], token: str | None = None) -> None:
    """Store the response so a later repeat replays it instead of redoing the work."""

    with db._lock, db.connect() as conn:
        query = (
            """UPDATE idempotency_keys
            SET state = 'completed', response_json = ?, completed_at = ?
            WHERE key = ?"""
        )
        params: list[Any] = [json.dumps(response, ensure_ascii=False, sort_keys=True), utc_now(), key]
        if token is not None:
            query += " AND state = 'claimed' AND claim_token = ?"
            params.append(token)
        conn.execute(query, params)


def release(db: Database, *, key: str, token: str | None = None) -> None:
    """Drop a claim after a failure, so a genuine retry can proceed.

    Only the claim is removed: a failed attempt produced no completed record to replay,
    and keeping a half-finished row would make the next attempt look like a duplicate.
    """

    with db._lock, db.connect() as conn:
        query = "DELETE FROM idempotency_keys WHERE key = ? AND state = 'claimed'"
        params: list[Any] = [key]
        if token is not None:
            query += " AND claim_token = ?"
            params.append(token)
        conn.execute(query, params)


def run_once(
    db: Database,
    *,
    key: str,
    scope: str,
    body: dict[str, Any],
    action: Callable[[], dict[str, Any]],
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> dict[str, Any]:
    """Claim, run, record. The only entry point endpoints should use.

    ``action`` runs at most once per key while the claim is held. If it raises, the claim
    is released so the caller can legitimately retry; if it succeeds, the response is
    stored and replays forever after.
    """

    outcome = claim(db, key=key, scope=scope, body=body, lease_seconds=lease_seconds)
    if not outcome.holder:
        return outcome.replay or {}
    try:
        response = action()
    except BaseException:
        release(db, key=key, token=outcome.token)
        raise
    complete(db, key=key, response=response, token=outcome.token)
    return response
