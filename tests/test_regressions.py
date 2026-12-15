from __future__ import annotations

import dataclasses
import threading
from pathlib import Path

import pytest
from starlette.responses import Response

from app import main as app_main
from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine
from app.memory import MemoryService
from app import tenancy


def test_memory_records_and_reads_are_tenant_scoped(tmp_path: Path):
    db = Database(tmp_path / "memory-tenants.db")
    tenancy.create_tenant(db, name="Alpha", tenant_id="ten-a")
    tenancy.create_tenant(db, name="Beta", tenant_id="ten-b")
    service = MemoryService(db)
    alpha = service.create(content="alpha fact", source_event="a", tenant_id="ten-a")
    beta = service.create(content="beta fact", source_event="b", tenant_id="ten-b")

    assert service.list(tenant_id="ten-a") == [alpha]
    assert service.list(tenant_id="ten-b") == [beta]
    with pytest.raises(KeyError):
        service.transition(beta["id"], "verified", tenant_id="ten-a")


def test_authenticated_memory_api_passes_tenant_id():
    tenant_id = "ten-memory-api-regression"
    if tenancy.get_tenant(app_main.db, tenant_id) is None:
        tenancy.create_tenant(app_main.db, name="Memory API", tenant_id=tenant_id)
    principal = tenancy.authenticate(
        app_main.db, tenancy.issue_key(app_main.db, tenant_id=tenant_id, role="operator")
    )
    record = app_main.create_memory(
        app_main.MemoryIn(content="tenant fact", source_event="test"), principal=principal
    )
    assert record["tenant_id"] == tenant_id
    assert all(item["tenant_id"] == tenant_id for item in app_main.list_memories(principal=principal))


def test_demo_endpoint_is_disabled_when_auth_is_required(monkeypatch):
    original = app_main.settings
    monkeypatch.setattr(app_main, "settings", dataclasses.replace(original, auth_required=True))
    with pytest.raises(app_main.HTTPException) as excinfo:
        app_main.demo(principal=None)
    assert excinfo.value.status_code == 404


def test_idempotency_key_cannot_cross_tenants():
    suffix = "regression"
    tenants = []
    for tenant_id in (f"ten-idem-a-{suffix}", f"ten-idem-b-{suffix}"):
        if tenancy.get_tenant(app_main.db, tenant_id) is None:
            tenancy.create_tenant(app_main.db, name=tenant_id, tenant_id=tenant_id)
        tenants.append(
            tenancy.authenticate(
                app_main.db, tenancy.issue_key(app_main.db, tenant_id=tenant_id, role="operator")
            )
        )
    body = app_main.IncidentIn(
        title="tenant idem", service="checkout", severity="SEV2", summary="same body"
    )
    key = "cross-tenant-idem-regression"
    app_main.create_incident(body, Response(), idempotency_key=key, principal=tenants[0])
    with pytest.raises(app_main.HTTPException) as excinfo:
        app_main.create_incident(body, Response(), idempotency_key=key, principal=tenants[1])
    assert excinfo.value.status_code == 409


def test_thread_dispatch_does_not_leave_a_pending_queue_row(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "thread-dispatch.db")
    seed_demo(db)
    started: list[tuple] = []

    class NoopThread:
        def __init__(self, *, target, args, daemon):
            started.append((target, args, daemon))

        def start(self):
            return None

    monkeypatch.setattr(threading, "Thread", NoopThread)
    engine = InvestigationEngine(db, dispatch="thread", sleeper=lambda _: None)
    run = engine.start("inc-001")
    assert started and started[0][1] == (run["id"],)
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM run_queue").fetchone()["n"] == 0


def test_retry_continues_the_incident_evidence_chain(tmp_path: Path):
    db = Database(tmp_path / "chain-retry.db")
    seed_demo(db)
    engine = InvestigationEngine(db, sleeper=lambda _: None)
    db.create_run({"id": "run-a", "incident_id": "inc-001", "status": "QUEUED", "current_step": "queued", "started_at": "now"})
    engine.run("run-a")
    db.update_run("run-a", status="QUEUED", current_step="queued")
    engine.run("run-a")
    assert db.verify_evidence_chain("inc-001")["valid"] is True


def test_terminal_action_cannot_be_reapproved_or_rejected():
    tenant_id = "ten-action-regression"
    if tenancy.get_tenant(app_main.db, tenant_id) is None:
        tenancy.create_tenant(app_main.db, name="Action regression", tenant_id=tenant_id)
    principal = tenancy.authenticate(
        app_main.db, tenancy.issue_key(app_main.db, tenant_id=tenant_id, role="operator")
    )
    incident_id = "inc-action-regression"
    app_main.db.insert_incident(
        {
            "id": incident_id,
            "title": "terminal action",
            "service": "checkout",
            "severity": "SEV2",
            "status": "OPEN",
            "summary": "test",
            "source": "test",
            "payload": {},
            "tenant_id": tenant_id,
        }
    )
    app_main.db.add_action(
        {
            "id": "action-terminal-regression",
            "incident_id": incident_id,
            "run_id": None,
            "label": "done",
            "description": "done",
            "risk": "low",
            "status": "REJECTED",
            "created_at": "now",
            "kind": "schedule_followup",
        }
    )
    with pytest.raises(app_main.HTTPException) as approve:
        app_main.approve_action("action-terminal-regression", principal=principal)
    with pytest.raises(app_main.HTTPException) as reject:
        app_main.reject_action("action-terminal-regression", principal=principal)
    assert approve.value.status_code == reject.value.status_code == 409

