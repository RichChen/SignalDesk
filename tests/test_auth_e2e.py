"""End-to-end auth behaviour through the ASGI app.

The unit tests call endpoint functions directly, which bypasses FastAPI's dependency
machinery. That is fine for the guards themselves and useless for proving that a request
**without** a credential is refused — a ``Depends`` default of ``None`` is exactly the sort of
thing that silently becomes anonymous access.

These tests go through ``TestClient`` with auth switched on, so the 401 path is exercised the
way a browser would hit it.
"""

from __future__ import annotations

import contextlib
import dataclasses
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app import main as app_main  # noqa: E402
from app import tenancy  # noqa: E402


@contextlib.contextmanager
def auth_required(enabled: bool):
    """Temporarily flip auth on for the live app.

    ``settings`` is a frozen dataclass, so the module global is swapped for a copy. ``main``
    reads it at call time, which is what makes this work without reimporting the app.
    """

    original = app_main.settings
    app_main.settings = dataclasses.replace(original, auth_required=enabled)
    try:
        yield
    finally:
        app_main.settings = original


def _client() -> TestClient:
    return TestClient(app_main.app)


def _tenant_with_key(role: str = "operator") -> tuple[str, str]:
    db = app_main.db
    tenant_id = f"ten-e2e-{role}"
    if tenancy.get_tenant(db, tenant_id) is None:
        tenancy.create_tenant(db, name=f"E2E {role}", tenant_id=tenant_id)
    return tenant_id, tenancy.issue_key(db, tenant_id=tenant_id, role=role)


def test_a_request_without_a_token_is_401():
    with auth_required(True):
        response = _client().get("/api/incidents")

    assert response.status_code == 401
    # A browser only prompts for a credential when told which scheme to use.
    assert response.headers["www-authenticate"].lower().startswith("bearer")


def test_a_malformed_token_is_401():
    with auth_required(True):
        response = _client().get("/api/incidents", headers={"Authorization": "Bearer nonsense"})

    assert response.status_code == 401


def test_a_valid_token_is_accepted():
    _, key = _tenant_with_key()

    with auth_required(True):
        response = _client().get("/api/incidents", headers={"Authorization": f"Bearer {key}"})

    assert response.status_code == 200


def test_health_stays_open_so_a_probe_can_reach_it():
    with auth_required(True):
        response = _client().get("/api/health")

    assert response.status_code == 200


def test_readiness_stays_open_and_checks_the_store():
    with auth_required(True):
        response = _client().get("/api/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["database"] == "ok"


def test_readiness_fails_closed_when_the_store_is_unavailable(monkeypatch):
    class BrokenStore:
        def connect(self):
            raise RuntimeError("database offline")

    monkeypatch.setattr(app_main, "db", BrokenStore())
    with pytest.raises(fastapi.HTTPException) as excinfo:
        app_main.readiness()

    assert excinfo.value.status_code == 503


def test_a_foreign_incident_is_404_over_http():
    tenant_id, key = _tenant_with_key("operator")
    app_main.db.insert_incident(
        {
            "id": "inc-e2e-foreign",
            "title": "belongs elsewhere",
            "service": "checkout",
            "severity": "SEV2",
            "status": "OPEN",
            "summary": "s",
            "source": "test",
            "payload": {},
            "tenant_id": "ten-somebody-else",
        }
    )

    with auth_required(True):
        response = _client().get(
            "/api/incidents/inc-e2e-foreign", headers={"Authorization": f"Bearer {key}"}
        )

    assert response.status_code == 404


def test_a_viewer_cannot_create_an_incident():
    _, key = _tenant_with_key("viewer")
    body = {
        "title": "blocked",
        "service": "checkout",
        "severity": "SEV2",
        "summary": "s",
    }

    with auth_required(True):
        response = _client().post(
            "/api/incidents", json=body, headers={"Authorization": f"Bearer {key}"}
        )

    assert response.status_code == 403


def test_an_operator_creates_an_incident_owned_by_its_tenant():
    tenant_id, key = _tenant_with_key("operator")
    body = {
        "title": "owned",
        "service": "checkout",
        "severity": "SEV2",
        "summary": "s",
    }

    with auth_required(True):
        response = _client().post(
            "/api/incidents",
            json=body,
            headers={"Authorization": f"Bearer {key}", "Idempotency-Key": "e2e-owned-1"},
        )

    assert response.status_code == 201
    payload = response.json()
    assert payload["tenant_id"] == tenant_id


def test_queue_health_requires_admin_over_http():
    _, key = _tenant_with_key("operator")

    with auth_required(True):
        response = _client().get("/api/queue", headers={"Authorization": f"Bearer {key}"})

    assert response.status_code == 403
