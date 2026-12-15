"""Every HTTP route must authenticate, and every incident route must authorize.

Isolation depends on a single chokepoint, so the failure mode that matters is a new
endpoint that forgets the guard. This module makes that failure loud: it walks the router
and asserts the properties per route, so adding an endpoint without a guard breaks the build
instead of shipping an open door.

It also drives the guards end to end — a second tenant gets 404 on a foreign incident, and a
viewer key cannot approve an action — because a guard that exists but is not called looks
identical to a guard that works.
"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fastapi = pytest.importorskip("fastapi")

from app import main as app_main  # noqa: E402
from app import tenancy  # noqa: E402
from app.tenancy import Forbidden, Principal, authenticate, create_tenant, issue_key  # noqa: E402

# Routes that may stay open. Each needs a written reason, because "we forgot" and
# "we decided" look the same in a diff.
OPEN_ROUTES = {
    "/": "serves the static dashboard shell, which contains no tenant data",
    "/api/health": "liveness probe; must answer before any credential is available",
    "/api/ready": "readiness probe checks store reachability before credentials exist",
    "/api/demo": "offline demo payload; contains no tenant data and is disabled in prod",
    "/docs": "interactive API reference; reveals only the shape of the API",
    "/redoc": "alternative API reference; same content as /docs",
    "/docs/oauth2-redirect": "FastAPI's OAuth helper page; no data",
    "/openapi.json": "the OpenAPI schema; reveals only the shape of the API",
}

# Routes whose path carries an incident id and therefore must call the incident guard.
INCIDENT_ROUTES = {
    "/api/incidents/{incident_id}",
    "/api/incidents/{incident_id}/evidence/review",
    "/api/incidents/{incident_id}/evidence/verify",
    "/api/incidents/{incident_id}/investigate",
    "/api/incidents/{incident_id}/investigate/specialists",
}


def _routes() -> dict[str, object]:
    """Key by ``METHOD path``: several endpoints share a path and differ only by method."""

    found: dict[str, object] = {}
    for route in app_main.app.routes:
        path = getattr(route, "path", None)
        endpoint = getattr(route, "endpoint", None)
        methods = getattr(route, "methods", None) or set()
        if not path or not endpoint:
            continue
        for method in methods:
            if method in {"HEAD", "OPTIONS"}:
                continue
            found[f"{method} {path}"] = endpoint
    return found


def _takes_principal(endpoint: object) -> bool:
    signature = inspect.signature(endpoint)  # type: ignore[arg-type]
    parameter = signature.parameters.get("principal")
    return parameter is not None


def test_every_route_authenticates_except_the_documented_ones():
    missing = [
        key
        for key, endpoint in _routes().items()
        if key.split(" ", 1)[1] not in OPEN_ROUTES and not _takes_principal(endpoint)
    ]

    assert missing == [], f"routes without an auth dependency: {missing}"


def test_open_routes_are_documented_with_a_reason():
    for path, reason in OPEN_ROUTES.items():
        assert reason.strip(), path


def test_incident_routes_call_the_guard():
    """A route can accept a principal and still forget to check the incident."""

    routes = _routes()
    checked = 0
    for key, endpoint in routes.items():
        method, path = key.split(" ", 1)
        if path not in INCIDENT_ROUTES:
            continue
        source = inspect.getsource(endpoint)  # type: ignore[arg-type]
        assert "_guard_incident" in source, f"{key} does not authorize the incident"
        checked += 1
    # The list must actually match real routes, otherwise this test silently passes on
    # a renamed endpoint.
    assert checked >= len(INCIDENT_ROUTES), f"only matched {checked} incident routes"


def test_write_routes_call_the_write_guard():
    routes = _routes()
    write_routes = {
        "POST /api/incidents",
        "POST /api/traces/ingest",
        "POST /api/memories",
        "POST /api/memories/{memory_id}/transition",
        "POST /api/incidents/{incident_id}/investigate",
        "POST /api/actions/{action_id}/approve",
        "POST /api/actions/{action_id}/reject",
    }
    present = write_routes & set(routes)
    assert present == write_routes, f"write-route list is stale: missing {write_routes - present}"
    for key in sorted(write_routes):
        source = inspect.getsource(routes[key])  # type: ignore[arg-type]
        assert "_guard_write" in source, f"{key} does not check the caller's role"


def _ensure_tenant(db, tenant_id: str, name: str) -> None:
    """Tenants are created once per process; the app database outlives a single test."""

    if tenancy.get_tenant(db, tenant_id) is None:
        create_tenant(db, name=name, tenant_id=tenant_id)


def _fixture_incident(db, incident_id: str, tenant_id: str) -> dict:
    incident = {
        "id": incident_id,
        "title": "tenant scoped",
        "service": "checkout",
        "severity": "SEV2",
        "status": "OPEN",
        "summary": "scoped",
        "source": "test",
        "payload": {},
        "tenant_id": tenant_id,
    }
    db.insert_incident(incident)
    return incident


def test_a_foreign_incident_is_a_404_not_a_403():
    """403 would confirm the id exists, which crosses tenants even without a body."""

    db = app_main.db
    _ensure_tenant(db, "ten-iso-alpha", "Alpha isolated")
    _ensure_tenant(db, "ten-iso-beta", "Beta isolated")
    beta = authenticate(db, issue_key(db, tenant_id="ten-iso-beta"))
    _fixture_incident(db, "inc-iso-alpha-1", "ten-iso-alpha")

    with pytest.raises(fastapi.HTTPException) as excinfo:
        app_main.get_incident("inc-iso-alpha-1", principal=beta)

    assert excinfo.value.status_code == 404


def test_a_viewer_cannot_approve_an_action():
    db = app_main.db
    _ensure_tenant(db, "ten-viewer", "Viewer corp")
    viewer = authenticate(db, issue_key(db, tenant_id="ten-viewer", role="viewer"))
    _fixture_incident(db, "inc-viewer-1", "ten-viewer")
    db.add_action(
        {
            "id": "action-viewer-1",
            "incident_id": "inc-viewer-1",
            "run_id": None,
            "label": "Pause rollout",
            "description": "d",
            "risk": "medium",
            "status": "PENDING",
            "created_at": "now",
        }
    )

    with pytest.raises(fastapi.HTTPException) as excinfo:
        app_main.approve_action("action-viewer-1", principal=viewer)

    assert excinfo.value.status_code == 403
    # The refusal must happen before the state change.
    assert db.get_action("action-viewer-1")["status"] == "PENDING"


def test_an_operator_can_approve_its_own_action():
    db = app_main.db
    _ensure_tenant(db, "ten-operator", "Operator corp")
    operator = authenticate(db, issue_key(db, tenant_id="ten-operator", role="operator"))
    _fixture_incident(db, "inc-operator-1", "ten-operator")
    db.add_action(
        {
            "id": "action-operator-1",
            "incident_id": "inc-operator-1",
            "run_id": None,
            "label": "Pause rollout",
            "description": "d",
            "risk": "medium",
            "status": "PENDING",
            "created_at": "now",
        }
    )

    result = app_main.approve_action("action-operator-1", principal=operator)

    assert result["status"] == "APPROVED"


def test_a_foreign_action_cannot_be_approved():
    """The action id is guessable-ish, so the incident must be authorized first."""

    db = app_main.db
    _ensure_tenant(db, "ten-owner", "Owner corp")
    _ensure_tenant(db, "ten-outsider", "Outsider corp")
    outsider = authenticate(db, issue_key(db, tenant_id="ten-outsider"))
    _fixture_incident(db, "inc-owner-1", "ten-owner")
    db.add_action(
        {
            "id": "action-owner-1",
            "incident_id": "inc-owner-1",
            "run_id": None,
            "label": "Pause rollout",
            "description": "d",
            "risk": "medium",
            "status": "PENDING",
            "created_at": "now",
        }
    )

    with pytest.raises(fastapi.HTTPException) as excinfo:
        app_main.approve_action("action-owner-1", principal=outsider)

    assert excinfo.value.status_code == 404
    assert db.get_action("action-owner-1")["status"] == "PENDING"


def test_list_incidents_is_scoped_per_tenant():
    db = app_main.db
    _ensure_tenant(db, "ten-list-a", "Lister A")
    _ensure_tenant(db, "ten-list-b", "Lister B")
    alpha = authenticate(db, issue_key(db, tenant_id="ten-list-a"))
    beta = authenticate(db, issue_key(db, tenant_id="ten-list-b"))
    _fixture_incident(db, "inc-list-a1", "ten-list-a")
    _fixture_incident(db, "inc-list-b1", "ten-list-b")

    alpha_ids = {item["id"] for item in app_main.list_incidents(principal=alpha)}
    beta_ids = {item["id"] for item in app_main.list_incidents(principal=beta)}

    assert "inc-list-a1" in alpha_ids and "inc-list-a1" not in beta_ids
    assert "inc-list-b1" in beta_ids and "inc-list-b1" not in alpha_ids


def test_auth_off_keeps_the_demo_working():
    """Default configuration must not require setup, or the offline demo breaks."""

    assert app_main.settings.auth_required is False
    assert app_main.current_principal(None) is None


def test_queue_health_is_admin_only_when_auth_is_on():
    db = app_main.db
    _ensure_tenant(db, "ten-queue", "Queue op")
    operator = authenticate(db, issue_key(db, tenant_id="ten-queue"))

    with pytest.raises(fastapi.HTTPException) as excinfo:
        app_main.queue_health(principal=operator)

    assert excinfo.value.status_code == 403


def test_cors_does_not_wildcard_origins():
    """A wildcard plus credentials lets any site read authenticated responses."""

    from app.config import settings

    assert "*" not in settings.cors_origins
