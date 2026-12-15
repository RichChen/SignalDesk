"""SSE timeline stream for investigation runs.

Covers event order, terminal close, missing-run 404, and cross-tenant 404
(same status/body as missing — never 403).
"""

from __future__ import annotations

import dataclasses
import json
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app import main as app_main  # noqa: E402
from app import tenancy  # noqa: E402
from app.db import utc_now  # noqa: E402


def _client() -> TestClient:
    return TestClient(app_main.app)


def _ensure_tenant(db, tenant_id: str, name: str) -> None:
    if tenancy.get_tenant(db, tenant_id) is None:
        tenancy.create_tenant(db, name=name, tenant_id=tenant_id)


def _seed_run(
    *,
    incident_id: str,
    run_id: str,
    tenant_id: str,
    status: str = "AWAITING_APPROVAL",
    timeline: list[tuple[str, str]] | None = None,
) -> None:
    db = app_main.db
    _ensure_tenant(db, tenant_id, tenant_id)
    if db.get_incident(incident_id) is None:
        db.insert_incident(
            {
                "id": incident_id,
                "title": "SSE fixture",
                "service": "checkout",
                "severity": "SEV2",
                "status": "INVESTIGATING",
                "summary": "sse",
                "source": "test",
                "payload": {},
                "tenant_id": tenant_id,
            }
        )
    if db.get_run(run_id) is None:
        db.create_run(
            {
                "id": run_id,
                "incident_id": incident_id,
                "status": status,
                "current_step": "policy_gate",
                "started_at": utc_now(),
            }
        )
        if status != "QUEUED" and status != "RUNNING":
            db.update_run(run_id, status=status)
    else:
        db.update_run(run_id, status=status)
    for kind, message in timeline or []:
        db.add_timeline(incident_id, kind, message, {"fixture": True}, run_id)


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    for block in raw.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].lstrip())
        if not data_lines:
            continue
        frames.append((event_name, json.loads("\n".join(data_lines))))
    return frames


def test_sse_emits_timeline_in_order_then_done():
    suffix = uuid.uuid4().hex[:8]
    incident_id = f"inc-sse-order-{suffix}"
    run_id = f"run-sse-order-{suffix}"
    _seed_run(
        incident_id=incident_id,
        run_id=run_id,
        tenant_id="ten-sse-order",
        status="AWAITING_APPROVAL",
        timeline=[
            ("step", "triage done"),
            ("evidence", "metrics attached"),
            ("diagnosis", "dependency timeout"),
        ],
    )

    with _client().stream("GET", f"/api/runs/{run_id}/events") as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        body = "".join(response.iter_text())

    frames = _parse_sse(body)
    names = [name for name, _ in frames]
    assert names[:3] == ["timeline", "timeline", "timeline"]
    assert names[-1] == "done"
    assert [payload["message"] for name, payload in frames if name == "timeline"] == [
        "triage done",
        "metrics attached",
        "dependency timeout",
    ]
    done = frames[-1][1]
    assert done["run_id"] == run_id
    assert done["status"] == "AWAITING_APPROVAL"
    assert done["events_sent"] == 3


def test_sse_closes_on_each_terminal_status(monkeypatch):
    monkeypatch.setattr(app_main, "SSE_POLL_INTERVAL_SECONDS", 0.01)
    suffix = uuid.uuid4().hex[:8]
    for status in sorted(app_main.SSE_TERMINAL_STATUSES):
        run_id = f"run-sse-term-{status.lower()}-{suffix}"
        _seed_run(
            incident_id=f"inc-sse-term-{status.lower()}-{suffix}",
            run_id=run_id,
            tenant_id="ten-sse-term",
            status=status,
            timeline=[("step", f"finished as {status}")],
        )
        with _client().stream("GET", f"/api/runs/{run_id}/events") as response:
            frames = _parse_sse("".join(response.iter_text()))
        assert frames[-1][0] == "done"
        assert frames[-1][1]["status"] == status


def test_sse_sends_heartbeat_while_run_is_active(monkeypatch):
    monkeypatch.setattr(app_main, "SSE_POLL_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(app_main, "SSE_HEARTBEAT_INTERVAL_SECONDS", 0.02)
    monkeypatch.setattr(app_main, "SSE_MAX_DURATION_SECONDS", 0.08)

    suffix = uuid.uuid4().hex[:8]
    run_id = f"run-sse-heartbeat-{suffix}"
    _seed_run(
        incident_id=f"inc-sse-heartbeat-{suffix}",
        run_id=run_id,
        tenant_id="ten-sse-heartbeat",
        status="RUNNING",
        timeline=[("step", "still working")],
    )

    with _client().stream("GET", f"/api/runs/{run_id}/events") as response:
        frames = _parse_sse("".join(response.iter_text()))

    names = [name for name, _ in frames]
    assert "timeline" in names
    assert "heartbeat" in names
    assert names[-1] == "timeout"
    assert frames[-1][1]["run_id"] == run_id


def test_sse_missing_run_is_404():
    response = _client().get("/api/runs/run-does-not-exist/events")
    assert response.status_code == 404
    assert response.json()["detail"] == "run not found"


def test_sse_cross_tenant_is_404_not_403():
    _seed_run(
        incident_id="inc-sse-owner",
        run_id="run-sse-owner",
        tenant_id="ten-sse-owner",
        status="COMPLETED",
        timeline=[("step", "owned")],
    )
    _ensure_tenant(app_main.db, "ten-sse-outsider", "Outsider")
    outsider_key = tenancy.issue_key(app_main.db, tenant_id="ten-sse-outsider")

    original = app_main.settings
    app_main.settings = dataclasses.replace(original, auth_required=True)
    try:
        response = _client().get(
            "/api/runs/run-sse-owner/events",
            headers={"Authorization": f"Bearer {outsider_key}"},
        )
    finally:
        app_main.settings = original

    assert response.status_code == 404
    assert response.json()["detail"] == "run not found"
