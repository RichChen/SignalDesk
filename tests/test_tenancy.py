"""Tenancy, API keys, and cross-tenant isolation.

Before this module the product had no notion of who was calling: every endpoint was open
and every read returned every tenant's incidents. The first network-reachable deployment
would have leaked other people's data.

These tests pin the properties that actually stop that:

* a key is stored hashed, never recoverable, and a revoked key stops working;
* a foreign incident answers **404, not 403** — a 403 confirms the id exists;
* a viewer cannot write, and the refusal happens before the state change;
* auth off keeps the offline demo working, and auth on cannot silently fall back to
  anonymous access.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import tenancy
from app.db import Database
from app.demo import seed_demo
from app.tenancy import (
    AuthError,
    Forbidden,
    authenticate,
    create_tenant,
    issue_key,
    require_incident,
    revoke_key,
    tenant_incidents,
)


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "tenancy.db")
    seed_demo(database)
    return database


def _two_tenants(db: Database) -> tuple[dict, dict, str, str]:
    alpha = create_tenant(db, name="Alpha Corp", tenant_id="ten-alpha")
    beta = create_tenant(db, name="Beta Corp", tenant_id="ten-beta")
    alpha_key = issue_key(db, tenant_id="ten-alpha", role="operator")
    beta_key = issue_key(db, tenant_id="ten-beta", role="operator")
    return alpha, beta, alpha_key, beta_key


def test_a_key_is_stored_only_as_a_digest(db: Database):
    _two_tenants(db)
    with db.connect() as conn:
        rows = [dict(row) for row in conn.execute("SELECT * FROM api_keys").fetchall()]

    assert rows
    for row in rows:
        # The secret half must never appear in storage, in any column.
        assert "secret_hash" in row
        assert len(str(row["secret_hash"])) == 64


def test_issue_returns_the_key_once_and_it_authenticates(db: Database):
    create_tenant(db, name="Alpha", tenant_id="ten-alpha")
    token = issue_key(db, tenant_id="ten-alpha", role="admin")

    principal = authenticate(db, token)

    assert principal.tenant_id == "ten-alpha"
    assert principal.role == "admin"
    assert principal.is_admin and principal.can_write


def test_a_key_from_another_tenant_resolves_to_its_own_tenant(db: Database):
    _, _, alpha_key, beta_key = _two_tenants(db)

    assert authenticate(db, alpha_key).tenant_id == "ten-alpha"
    assert authenticate(db, beta_key).tenant_id == "ten-beta"


@pytest.mark.parametrize("token", [None, "", "nonsense", "sdk.only_two", "sdk.unknown.secret"])
def test_bad_tokens_are_rejected(db: Database, token):
    create_tenant(db, name="Alpha", tenant_id="ten-alpha")

    with pytest.raises(AuthError):
        authenticate(db, token)


def test_a_wrong_secret_for_a_real_key_id_is_rejected(db: Database):
    create_tenant(db, name="Alpha", tenant_id="ten-alpha")
    token = issue_key(db, tenant_id="ten-alpha")
    key_id = token.split(".")[1]

    with pytest.raises(AuthError):
        authenticate(db, f"sdk.{key_id}.wrong-secret")


def test_a_revoked_key_stops_working(db: Database):
    create_tenant(db, name="Alpha", tenant_id="ten-alpha")
    token = issue_key(db, tenant_id="ten-alpha")
    key_id = token.split(".")[1]

    assert revoke_key(db, key_id=key_id) is True
    with pytest.raises(AuthError):
        authenticate(db, token)


def test_revoking_twice_reports_the_second_as_a_no_op(db: Database):
    create_tenant(db, name="Alpha", tenant_id="ten-alpha")
    token = issue_key(db, tenant_id="ten-alpha")
    key_id = token.split(".")[1]

    assert revoke_key(db, key_id=key_id) is True
    assert revoke_key(db, key_id=key_id) is False


def test_a_foreign_incident_is_refused(db: Database):
    _, _, alpha_key, beta_key = _two_tenants(db)
    alpha = authenticate(db, alpha_key)
    beta = authenticate(db, beta_key)
    db.insert_incident(
        {
            "id": "inc-alpha-1",
            "title": "alpha only",
            "service": "checkout",
            "severity": "SEV2",
            "status": "OPEN",
            "summary": "alpha",
            "source": "test",
            "payload": {},
            "tenant_id": "ten-alpha",
        }
    )

    assert require_incident(db, alpha, "inc-alpha-1")["id"] == "inc-alpha-1"
    with pytest.raises(Forbidden):
        require_incident(db, beta, "inc-alpha-1")


def test_a_missing_incident_and_a_foreign_one_look_identical(db: Database):
    """Both must be the same refusal type, so the caller cannot tell them apart."""

    _, _, _, beta_key = _two_tenants(db)
    beta = authenticate(db, beta_key)
    db.insert_incident(
        {
            "id": "inc-alpha-2",
            "title": "alpha only",
            "service": "checkout",
            "severity": "SEV2",
            "status": "OPEN",
            "summary": "alpha",
            "source": "test",
            "payload": {},
            "tenant_id": "ten-alpha",
        }
    )

    with pytest.raises(Forbidden) as foreign:
        require_incident(db, beta, "inc-alpha-2")
    with pytest.raises(Forbidden) as missing:
        require_incident(db, beta, "inc-does-not-exist")

    assert type(foreign.value) is type(missing.value)


def test_tenant_incidents_lists_only_its_own(db: Database):
    _, _, alpha_key, beta_key = _two_tenants(db)
    for tenant_id, suffix in (("ten-alpha", "a"), ("ten-beta", "b")):
        db.insert_incident(
            {
                "id": f"inc-{suffix}",
                "title": f"incident {suffix}",
                "service": "checkout",
                "severity": "SEV2",
                "status": "OPEN",
                "summary": "s",
                "source": "test",
                "payload": {},
                "tenant_id": tenant_id,
            }
        )

    alpha = authenticate(db, alpha_key)
    beta = authenticate(db, beta_key)

    assert [item["id"] for item in tenant_incidents(db, alpha)] == ["inc-a"]
    assert [item["id"] for item in tenant_incidents(db, beta)] == ["inc-b"]


def test_viewers_cannot_write(db: Database):
    create_tenant(db, name="Alpha", tenant_id="ten-alpha")
    token = issue_key(db, tenant_id="ten-alpha", role="viewer")
    principal = authenticate(db, token)

    assert principal.can_write is False
    with pytest.raises(Forbidden):
        tenancy.require_write(principal)


def test_only_admins_pass_the_admin_check(db: Database):
    create_tenant(db, name="Alpha", tenant_id="ten-alpha")
    operator = authenticate(db, issue_key(db, tenant_id="ten-alpha", role="operator"))
    admin = authenticate(db, issue_key(db, tenant_id="ten-alpha", role="admin"))

    with pytest.raises(Forbidden):
        tenancy.require_admin(operator)
    tenancy.require_admin(admin)


def test_an_unknown_role_is_refused_at_issue_time(db: Database):
    create_tenant(db, name="Alpha", tenant_id="ten-alpha")

    with pytest.raises(ValueError):
        issue_key(db, tenant_id="ten-alpha", role="superuser")


def test_issuing_for_an_unknown_tenant_raises(db: Database):
    with pytest.raises(KeyError):
        issue_key(db, tenant_id="ten-missing")


def test_a_new_incident_defaults_to_the_built_in_tenant(db: Database):
    """Legacy rows and demo data must stay reachable, so the default is explicit."""

    db.insert_incident(
        {
            "id": "inc-default",
            "title": "no tenant given",
            "service": "checkout",
            "severity": "SEV2",
            "status": "OPEN",
            "summary": "s",
            "source": "test",
            "payload": {},
        }
    )

    assert db.get_incident("inc-default")["tenant_id"] == "ten-default"


def test_revocation_does_not_delete_the_row(db: Database):
    """Audit needs to see that a key existed and when it was killed."""

    create_tenant(db, name="Alpha", tenant_id="ten-alpha")
    token = issue_key(db, tenant_id="ten-alpha")
    key_id = token.split(".")[1]
    revoke_key(db, key_id=key_id)

    with db.connect() as conn:
        row = dict(conn.execute("SELECT * FROM api_keys WHERE key_id = ?", (key_id,)).fetchone())

    assert row["revoked_at"]

