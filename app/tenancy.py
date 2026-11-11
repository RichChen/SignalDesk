"""Tenants, API keys, and the authorization chokepoint.

The product had no notion of who was calling. Every endpoint was open, and every read
returned every tenant's incidents, so the first time it faced a network it would have
leaked other people's data.

Two decisions shape this module.

**Keys are stored hashed.** A key is shown once, at creation, and only its SHA-256 digest
is kept. A database dump therefore cannot be replayed as credentials, and there is
deliberately no "show me the key again" path.

**Authorization happens at the resource, once per request.** Every incident-scoped endpoint
resolves the incident through ``require_incident`` before touching anything else. The
alternative — adding ``AND tenant_id = ?`` to each of the thirty statements in ``db.py`` —
fails open the first time somebody writes a new query and forgets the clause. A single
chokepoint fails closed and is testable in one place.

The honest limit of that choice: ``db.py`` methods themselves remain unscoped, so isolation
depends on every endpoint going through the guard. ``tests/test_tenancy.py`` asserts that
each incident-scoped route does, and a missing guard therefore fails the build rather than
shipping quietly.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from typing import Any

from .db import Database, utc_now

KEY_PREFIX = "sdk"
# A key is ``sdk.<id>.<secret>``. The separator must not occur in either half: the secret
# comes from ``secrets.token_urlsafe``, whose alphabet includes ``-`` and ``_``. Using ``_``
# as the separator (the first attempt) made a legitimate key unparseable whenever the random
# secret happened to contain one — a real bug, caught by the tenancy tests.
_SPLIT = "."

ROLES = {"admin", "operator", "viewer"}


class AuthError(Exception):
    """No usable credential was presented."""


class Forbidden(Exception):
    """The credential is valid but does not permit this action."""


@dataclass(frozen=True)
class Principal:
    """Who is calling. Every authorized request carries one."""

    tenant_id: str
    tenant_name: str
    key_id: str
    role: str

    @property
    def can_write(self) -> bool:
        return self.role in {"admin", "operator"}

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def create_tenant(db: Database, *, name: str, tenant_id: str | None = None) -> dict[str, Any]:
    identifier = tenant_id or f"ten-{uuid.uuid4().hex[:10]}"
    record = {"id": identifier, "name": name, "created_at": utc_now()}
    with db._lock, db.connect() as conn:
        conn.execute(
            "INSERT INTO tenants (id,name,created_at) VALUES (?,?,?)",
            (record["id"], record["name"], record["created_at"]),
        )
    return record


def issue_key(db: Database, *, tenant_id: str, role: str = "operator", label: str = "") -> str:
    """Create a key and return it **once**. Only the digest is stored."""

    if role not in ROLES:
        raise ValueError(f"unknown role: {role}")
    tenant = get_tenant(db, tenant_id)
    if tenant is None:
        raise KeyError(tenant_id)

    key_id = uuid.uuid4().hex[:12]
    secret = secrets.token_urlsafe(24)
    if _SPLIT in secret:  # pragma: no cover - token_urlsafe never emits a dot
        raise AssertionError("separator leaked into the secret")
    token = f"{KEY_PREFIX}{_SPLIT}{key_id}{_SPLIT}{secret}"
    with db._lock, db.connect() as conn:
        conn.execute(
            """INSERT INTO api_keys (key_id,tenant_id,role,label,secret_hash,created_at)
            VALUES (?,?,?,?,?,?)""",
            (key_id, tenant_id, role, label, _digest(secret), utc_now()),
        )
    return token


def get_tenant(db: Database, tenant_id: str) -> dict[str, Any] | None:
    with db._lock, db.connect() as conn:
        row = conn.execute("SELECT * FROM tenants WHERE id = ?", (tenant_id,)).fetchone()
    return dict(row) if row else None


def revoke_key(db: Database, *, key_id: str) -> bool:
    revoked_at = utc_now()
    with db._lock, db.connect() as conn:
        cursor = conn.execute(
            "UPDATE api_keys SET revoked_at = ? WHERE key_id = ? AND revoked_at IS NULL",
            (revoked_at, key_id),
        )
        return cursor.rowcount == 1


def authenticate(db: Database, token: str | None) -> Principal:
    """Resolve a bearer token to a principal, or raise ``AuthError``.

    The comparison is ``hmac.compare_digest`` so a wrong secret does not leak its length or
    prefix through timing. Revoked keys are rejected with the same error as unknown ones,
    because distinguishing them tells an attacker their key was once real.
    """

    if not token:
        raise AuthError("missing bearer token")
    parts = token.split(_SPLIT)
    if len(parts) != 3 or parts[0] != KEY_PREFIX:
        raise AuthError("malformed token")
    _, key_id, secret = parts
    with db._lock, db.connect() as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE key_id = ?", (key_id,)).fetchone()
    if row is None:
        raise AuthError("unknown key")
    record = dict(row)
    if record["revoked_at"]:
        raise AuthError("unknown key")
    if not hmac.compare_digest(_digest(secret), str(record["secret_hash"])):
        raise AuthError("unknown key")

    tenant = get_tenant(db, str(record["tenant_id"]))
    if tenant is None:  # pragma: no cover - orphan key
        raise AuthError("unknown key")
    return Principal(
        tenant_id=str(record["tenant_id"]),
        tenant_name=str(tenant["name"]),
        key_id=str(record["key_id"]),
        role=str(record["role"]),
    )


def require_incident(db: Database, principal: Principal, incident_id: str) -> dict[str, Any]:
    """Fetch an incident the caller owns, or raise ``Forbidden``.

    Deliberately returns the same refusal for "does not exist" and "belongs to somebody
    else": a distinct 403 for a foreign id would confirm that the id exists, which is a
    cross-tenant information leak even without returning the body.
    """

    incident = db.get_incident(incident_id)
    if incident is None or str(incident.get("tenant_id")) != principal.tenant_id:
        raise Forbidden(incident_id)
    return incident


def require_write(principal: Principal) -> None:
    if not principal.can_write:
        raise Forbidden("role does not permit writes")


def require_admin(principal: Principal) -> None:
    if not principal.is_admin:
        raise Forbidden("admin role required")


def tenant_incidents(db: Database, principal: Principal) -> list[dict[str, Any]]:
    """List only this tenant's incidents.

    This is the one place a list query is scoped by tenant in SQL rather than by the
    per-resource guard, because a list has no single resource to authorize.
    """

    with db._lock, db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM incidents WHERE tenant_id = ? ORDER BY updated_at DESC",
            (principal.tenant_id,),
        ).fetchall()
    return [Database._decode_incident(dict(row)) for row in rows]
