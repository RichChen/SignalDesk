import pytest

from app.action_executor import KIND_SPECS
from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine
from app.telemetry import DemoTelemetry, TelemetryObservation, correlated_rollout_version


def observation(source, claim, **metadata):
    return TelemetryObservation(source, claim, "", 0.9, metadata)


def run_case(tmp_path, service, telemetry=None, incident_id="incoming"):
    db = Database(tmp_path / "action.db")
    seed_demo(db)
    if incident_id == "incoming":
        db.insert_incident(dict(id=incident_id, title="Error alert", service=service, severity="SEV2",
                                summary="Service error budget alert", source="webhook"))
    db.create_run(dict(id="run-case", incident_id=incident_id, status="QUEUED",
                       current_step="queued", started_at="now"))
    InvestigationEngine(db, telemetry=telemetry, sleeper=lambda _: None).run("run-case")
    return db


@pytest.mark.parametrize("service", ["notification-api", "payments", "unknown"])
@pytest.mark.parametrize("has_deployment", [True, False])
def test_proposal_depends_on_release_evidence_for_this_incident(tmp_path, service, has_deployment):
    class Connector:
        def inspect(self, incident):
            rows = [observation("metrics", "Request failures increased", service=service, anomalous=True)]
            if has_deployment:
                rows.append(observation("deploys", "A deployment was recorded", service=service,
                                        version="release-abc", within_alert_window=True))
            return rows

    db = run_case(tmp_path, service, Connector())
    action, = db.list_actions("incoming")
    expects_pause = has_deployment and service != "unknown"
    expected = "pause_rollout" if expects_pause else "schedule_followup"
    assert action["kind"] == expected
    assert action["risk"] == KIND_SPECS[expected]["risk"]
    if service == "unknown":
        assert "candidate services" in action["description"]
        assert "unknown" not in action["description"]
    else:
        assert service in action["description"]
    diagnosis = db.get_run("run-case")["diagnosis"]
    assert "Request failures increased" in diagnosis
    for text in (action["description"], diagnosis):
        assert ("release-abc" in text) == expects_pause
        assert "search freshness" not in text
        assert "2026.11.07.3" not in text
        assert "minutes" not in text


@pytest.mark.parametrize("deployments, anomaly", [
    ([{"head_ref": "release-abc"}], True),
    ([{"service": "other", "within_alert_window": True, "version": "release-abc"}], True),
    ([{"service": "api", "within_alert_window": False, "version": "release-abc"}], True),
    ([{"service": "api", "within_alert_window": True, "version": ""}], True),
    ([{"service": "api", "within_alert_window": True, "version": "release-abc"}], False),
    ([{"service": "api", "within_alert_window": True, "version": v} for v in ("v1", "v2")], True),
])
def test_ambiguous_or_uncorroborated_rollouts_cannot_trigger_a_pause(deployments, anomaly):
    rows = [observation("metrics", "Sample collected", service="api", anomalous=anomaly)]
    rows.extend(observation("deploys", "Change recorded", **fields) for fields in deployments)
    assert correlated_rollout_version("api", rows) is None


def test_seeded_demo_still_proposes_an_identified_release(tmp_path):
    db = run_case(tmp_path, "notification-api", DemoTelemetry(), "inc-001")
    action, = db.list_actions("inc-001")
    assert action["kind"] == "pause_rollout"
    assert "2026.11.07.3" in action["description"]


def test_same_service_runbook_without_incident_telemetry_abstains(tmp_path):
    db = run_case(tmp_path, "notification-api", DemoTelemetry())
    run = db.get_run("run-case")
    assert run["status"] == "ABSTAINED"
    assert "insufficient" in run["diagnosis"]
    assert db.list_actions("incoming") == []
    assert [item["source"] for item in db.list_evidence("incoming", "run-case")] == ["runbook", "synthesis"]
