from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Iterable, Sequence
from typing import Any, Protocol


@dataclass(frozen=True)
class TelemetryObservation:
    source: str
    claim: str
    detail: str
    confidence: float
    metadata: dict[str, Any]


def correlated_rollout_version(service: str, observations: Sequence[TelemetryObservation]) -> str | None:
    """Require one identified release in the incident window and a service-local symptom.

    Connectors can mark a deployed version with within_alert_window and an alert-window
    metric, log or health anomaly with anomalous. Raw samples and Git diffs lack these
    assertions and cannot authorize a rollout proposal.
    """
    if not service.strip() or service.strip().casefold() == "unknown":
        return None
    versions: set[str] = set()
    has_anomaly = False
    for observation in observations:
        metadata = observation.metadata
        if metadata.get("service") != service:
            continue
        if observation.source == "deploys" and metadata.get("within_alert_window") is True:
            version = metadata.get("version")
            if not isinstance(version, str) or not version.strip():
                return None
            versions.add(version.strip())
        elif observation.source in {"metrics", "logs", "health"} and metadata.get("anomalous") is True:
            has_anomaly = True
    return next(iter(versions)) if has_anomaly and len(versions) == 1 else None


class TelemetryConnector(Protocol):
    """Read-only connector contract for external telemetry providers.

    Implementations may wrap Prometheus, Loki, a deployment API, or a local
    fixture.  The contract intentionally has one operation and no mutation
    methods, so callers can inject connectors without granting write access.
    """

    name: str

    def inspect(self, incident: dict[str, Any]) -> Sequence[TelemetryObservation]:
        """Return observations for an incident without changing provider state."""


class ReadOnlyTelemetry:
    """Compose injected read-only connectors and attach auditable provenance."""

    def __init__(self, connectors: Iterable[TelemetryConnector]):
        self.connectors = tuple(connectors)

    def inspect(self, incident: dict[str, Any]) -> list[TelemetryObservation]:
        observations: list[TelemetryObservation] = []
        for connector in self.connectors:
            connector_name = (
                getattr(connector, "name", None)
                or connector.__class__.__name__
            )
            for observation in connector.inspect(incident):
                metadata = dict(observation.metadata)
                metadata.update({"connector": connector_name, "access": "read-only"})
                observations.append(
                    TelemetryObservation(
                        source=observation.source,
                        claim=observation.claim,
                        detail=observation.detail,
                        confidence=observation.confidence,
                        metadata=metadata,
                    )
                )
        return observations


class DemoTelemetry:
    """Offline adapters with the same shape as real health/log/deploy connectors.

    The fixture adapter declares its own provenance so a default offline run
    records ``connector=demo-fixture`` instead of leaving evidence unattributed.
    """

    name = "demo-fixture"

    @staticmethod
    def _metadata(**fields: Any) -> dict[str, Any]:
        return {**fields, "connector": "demo-fixture", "access": "read-only"}

    def inspect(self, incident: dict[str, Any]) -> list[TelemetryObservation]:
        service = incident["service"]
        # Only the two seeded incidents own this fixture history. A newly ingested
        # alert can have the same service name while describing an unrelated event.
        fixture_id = {"notification-api": "inc-001", "search-index": "inc-002"}.get(service)
        if ("id" in incident or "source" in incident) and (
            incident.get("id") != fixture_id or incident.get("source") != "demo-monitor"
        ):
            return []
        payload = incident.get("payload", {})
        if service == "notification-api":
            error_rate = payload.get("error_rate", 18)
            anomalous = isinstance(error_rate, (int, float)) and error_rate > 15
            claim = "Error rate rose above the alert threshold" if anomalous else "Sampled the notification error rate"
            return [
                TelemetryObservation("metrics", claim, f"5xx={error_rate}% over the last 10 minutes", 0.99, self._metadata(service=service, anomalous=anomalous, metric="http_5xx_rate", window="10m")),
                TelemetryObservation("logs", "Requests are timing out while waiting for the template dependency", "timeout waiting for template-renderer after 2.0s; 184 occurrences", 0.95, self._metadata(pattern="upstream_timeout", count=184)),
                TelemetryObservation("deploys", "A rollout completed shortly before the first symptom", "notification-api 2026.11.07.3 deployed 7 minutes before the alert", 0.88, self._metadata(service=service, within_alert_window=True, version="2026.11.07.3", minutes_before_alert=7)),
                TelemetryObservation("health", "The dependency is degraded while the primary process is healthy", "template-renderer p95=2.4s, notification-api CPU=41%", 0.91, self._metadata(dependency="template-renderer", cpu="41%")),
            ]
        if service != "search-index":
            return []
        return [
            TelemetryObservation("metrics", "The alert signal is below the critical threshold", "p95=740ms and error rate=0.6%", 0.91, self._metadata(metric="p95_latency")),
            TelemetryObservation("logs", "No matching error burst was found in the last 15 minutes", "0 error clusters above baseline", 0.84, self._metadata(clusters=0)),
            TelemetryObservation("deploys", "The last deploy is outside the alert window", "search-index 2026.11.06.1 deployed 9 hours earlier", 0.82, self._metadata(version="2026.11.06.1")),
        ]

