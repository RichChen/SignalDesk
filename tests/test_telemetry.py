from app.telemetry import DemoTelemetry, ReadOnlyTelemetry, TelemetryObservation
from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine


class FixtureConnector:
    name = "prometheus-fixture"

    def inspect(self, incident):
        return [
            TelemetryObservation(
                "metrics",
                "A fixture metric was read",
                f"service={incident['service']}",
                0.7,
                {"metric": "fixture_metric"},
            )
        ]


def test_read_only_boundary_adds_auditable_connector_provenance():
    telemetry = ReadOnlyTelemetry([FixtureConnector()])

    first = telemetry.inspect({"service": "demo"})
    second = telemetry.inspect({"service": "demo"})

    assert first == second
    assert first[0].source == "metrics"
    assert first[0].metadata == {
        "metric": "fixture_metric",
        "connector": "prometheus-fixture",
        "access": "read-only",
    }


def test_demo_telemetry_default_shape_is_unchanged():
    observations = DemoTelemetry().inspect({"service": "notification-api", "payload": {"error_rate": 21}})

    assert [item.source for item in observations] == ["metrics", "logs", "deploys", "health"]
    assert observations[0].detail == "5xx=21% over the last 10 minutes"


def test_investigation_persists_connector_provenance(tmp_path):
    db = Database(tmp_path / "connector.db")
    seed_demo(db)
    engine = InvestigationEngine(db, telemetry=ReadOnlyTelemetry([FixtureConnector()]), sleeper=lambda _: None)
    db.create_run({"id": "run-connector", "incident_id": "inc-001", "status": "QUEUED", "current_step": "queued", "started_at": "now"})

    engine.run("run-connector")

    evidence = db.list_evidence("inc-001", "run-connector")
    assert evidence[0]["metadata"] == {
        "metric": "fixture_metric",
        "connector": "prometheus-fixture",
        "access": "read-only",
    }
