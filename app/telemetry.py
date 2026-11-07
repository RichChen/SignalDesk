from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TelemetryObservation:
    source: str
    claim: str
    detail: str
    confidence: float
    metadata: dict[str, Any]


class DemoTelemetry:
    """Offline adapters with the same shape as real health/log/deploy connectors."""

    def inspect(self, incident: dict[str, Any]) -> list[TelemetryObservation]:
        service = incident["service"]
        payload = incident.get("payload", {})
        if service == "notification-api":
            return [
                TelemetryObservation("metrics", "Error rate rose above the alert threshold", f"5xx={payload.get('error_rate', 18)}% over the last 10 minutes", 0.99, {"metric": "http_5xx_rate", "window": "10m"}),
                TelemetryObservation("logs", "Requests are timing out while waiting for the template dependency", "timeout waiting for template-renderer after 2.0s; 184 occurrences", 0.95, {"pattern": "upstream_timeout", "count": 184}),
                TelemetryObservation("deploys", "A rollout completed shortly before the first symptom", "notification-api 2026.11.07.3 deployed 7 minutes before the alert", 0.88, {"version": "2026.11.07.3", "minutes_before_alert": 7}),
                TelemetryObservation("health", "The dependency is degraded while the primary process is healthy", "template-renderer p95=2.4s, notification-api CPU=41%", 0.91, {"dependency": "template-renderer", "cpu": "41%"}),
            ]
        return [
            TelemetryObservation("metrics", "The alert signal is below the critical threshold", "p95=740ms and error rate=0.6%", 0.91, {"metric": "p95_latency"}),
            TelemetryObservation("logs", "No matching error burst was found in the last 15 minutes", "0 error clusters above baseline", 0.84, {"clusters": 0}),
            TelemetryObservation("deploys", "The last deploy is outside the alert window", "search-index 2026.11.06.1 deployed 9 hours earlier", 0.82, {"version": "2026.11.06.1"}),
        ]

