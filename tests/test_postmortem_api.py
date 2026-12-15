"""The postmortem endpoint: same content as the generator, plus a self-check gate.

An endpoint that serves a report without verifying it is worse than no endpoint: it makes a
structurally broken document look authoritative. These tests cover the wiring, the ``md``
rendering, and the fact that a failing self-check refuses to answer.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

fastapi = pytest.importorskip("fastapi")

from app import main as app_main  # noqa: E402
from app import postmortem  # noqa: E402
from app.telemetry import ReadOnlyTelemetry, TelemetryObservation  # noqa: E402


def _incident_with_run() -> tuple[str, str]:
    """A completed run, built through the engine so the chain and timeline are real."""

    db = app_main.db
    suffix = uuid.uuid4().hex[:8]
    incident_id = f"inc-pm-{suffix}"
    db.insert_incident(
        {
            "id": incident_id,
            "title": "postmortem fixture",
            "service": "search-index",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "fixture",
            "source": "test",
            "payload": {},
            "tenant_id": "ten-default",
        }
    )
    class SearchTelemetry:
        name = "postmortem-fixture"

        def inspect(self, incident):
            assert incident["id"] == incident_id
            fields = {"service": incident["service"]}
            return [
                TelemetryObservation("metrics", "Index updates are delayed", "oldest update age=9m", 0.9, fields),
                TelemetryObservation("logs", "Consumer restarted", "1 restart", 0.9, fields),
                TelemetryObservation("health", "Consumer passed its readiness check", "ready", 0.9, fields),
            ]

    engine = app_main.InvestigationEngine(db, telemetry=ReadOnlyTelemetry([SearchTelemetry()]),
                                          sleeper=lambda _: None, dispatch="queue")
    run = engine.start(incident_id)
    engine.run(run["id"])
    return incident_id, run["id"]


def test_the_endpoint_returns_a_verifiable_report():
    incident_id, run_id = _incident_with_run()

    payload = app_main.get_postmortem(incident_id, run_id, "json", principal=None)

    assert payload["verification"] == {"ok": True, "problems": []}
    assert payload["stats"]["evidence_rows"] >= 5
    assert payload["stats"]["unresolved"] == 0
    assert payload["incident"]["id"] == incident_id


def test_the_markdown_form_carries_the_same_content():
    incident_id, run_id = _incident_with_run()

    payload = app_main.get_postmortem(incident_id, run_id, "json", principal=None)
    markdown = app_main.get_postmortem(incident_id, run_id, "md", principal=None)

    text = markdown.body.decode() if hasattr(markdown, "body") else str(markdown)
    assert "# Postmortem" in text
    for entry in payload["evidence"]:
        # The quoted claim must survive into the rendering; a summary that drops the quotes is
        # no longer a cited document.
        assert entry["text"].split(": ", 1)[-1] in text


def test_an_unknown_incident_is_404():
    with pytest.raises(fastapi.HTTPException) as excinfo:
        app_main.get_postmortem("inc-missing-pm", None, "json", principal=None)
    assert excinfo.value.status_code == 404


def test_a_run_from_another_incident_is_404():
    incident_id, _ = _incident_with_run()
    _, foreign_run = _incident_with_run()

    with pytest.raises(fastapi.HTTPException) as excinfo:
        app_main.get_postmortem(incident_id, foreign_run, "json", principal=None)

    assert excinfo.value.status_code == 404


def test_a_failing_self_check_refuses_to_serve(monkeypatch):
    """Serving a broken report as if sound is worse than not serving it."""

    incident_id, run_id = _incident_with_run()

    monkeypatch.setattr(postmortem, "verify", lambda *a, **k: ["fabricated problem"])

    with pytest.raises(fastapi.HTTPException) as excinfo:
        app_main.get_postmortem(incident_id, run_id, "json", principal=None)

    assert excinfo.value.status_code == 500
    assert "failed self-verification" in str(excinfo.value.detail)


def test_the_report_is_scoped_to_the_requested_run():
    incident_id, run_id = _incident_with_run()

    payload = app_main.get_postmortem(incident_id, run_id, "json", principal=None)

    assert [run["id"] for run in payload["runs"]] == [run_id]
