"""Small, opt-in Prometheus HTTP JSON telemetry connector.

The adapter is deliberately separate from :mod:`app.telemetry` so the demo
continues to use deterministic fixtures.  A transport can be injected for
tests or an in-process HTTP client.  No network request is made while the
connector is disabled (the default).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx

from app.telemetry import DemoTelemetry, ReadOnlyTelemetry, TelemetryObservation, TelemetryConnector


class PrometheusJSONConnector:
    """Read one Prometheus instant-query response as telemetry observations.

    Only ``inspect`` is exposed.  The connector sends a GET request to
    ``/api/v1/query`` and expects the standard ``status/data/result`` JSON
    envelope.  ``transport`` is useful for deterministic tests, while
    ``enabled=False`` keeps the default completely offline.
    """

    name = "prometheus-http"

    def __init__(
        self,
        base_url: str,
        *,
        query: str | None = None,
        transport: httpx.BaseTransport | None = None,
        enabled: bool = False,
        timeout: float = 5.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.query = query
        self.transport = transport
        self.enabled = enabled
        self.timeout = timeout

    def inspect(self, incident: dict[str, Any]) -> Sequence[TelemetryObservation]:
        """Query Prometheus without changing provider state."""

        if not self.enabled:
            return []

        selected_query = incident.get("telemetry_query") or self.query
        if not selected_query:
            return []

        with httpx.Client(
            base_url=self.base_url,
            transport=self.transport,
            timeout=self.timeout,
        ) as client:
            response = client.get("/api/v1/query", params={"query": selected_query})
            response.raise_for_status()
            payload = response.json()

        if payload.get("status") != "success":
            return []
        data = payload.get("data")
        if not isinstance(data, dict):
            return []
        results = data.get("result")
        if not isinstance(results, list):
            return []

        observations: list[TelemetryObservation] = []
        for result in results:
            if not isinstance(result, dict):
                continue
            labels = result.get("metric")
            if not isinstance(labels, dict):
                labels = {}
            value = result.get("value", result.get("values"))
            if value is None:
                continue
            metric_name = labels.get("__name__", "query")
            detail = json.dumps(
                {"labels": labels, "value": value},
                sort_keys=True,
                separators=(",", ":"),
            )
            observations.append(
                TelemetryObservation(
                    source="metrics",
                    claim=f"Prometheus returned a {metric_name} sample",
                    detail=detail,
                    confidence=0.9,
                    metadata={
                        "connector": self.name,
                        "access": "read-only",
                        "provider": "prometheus",
                        "query": selected_query,
                        "labels": labels,
                        "value": value,
                    },
                )
            )
        return observations


def telemetry_from_settings(settings: Any) -> TelemetryConnector:
    """Build the application telemetry boundary from runtime settings.

    The deterministic demo remains the default. Prometheus and Loki-style
    connectors are added only when both a URL and an explicit enable flag are
    present.
    """

    base = DemoTelemetry()
    connectors: list[TelemetryConnector] = [base]

    prometheus_url = (getattr(settings, "prometheus_url", "") or "").strip()
    prometheus_enabled = bool(getattr(settings, "prometheus_enabled", False))
    if prometheus_url and prometheus_enabled:
        connectors.append(
            PrometheusJSONConnector(
                prometheus_url,
                query=getattr(settings, "prometheus_query", "") or None,
                enabled=True,
                timeout=float(getattr(settings, "prometheus_timeout_seconds", 5.0)),
            )
        )

    # Imported lazily so the Prometheus module stays free of a hard dependency
    # on the Loki module and future connectors can be added incrementally.
    from app.telemetry_loki import LokiJSONConnector

    loki_url = (getattr(settings, "loki_url", "") or "").strip()
    loki_enabled = bool(getattr(settings, "loki_enabled", False))
    if loki_url and loki_enabled:
        connectors.append(
            LokiJSONConnector(
                loki_url,
                query=getattr(settings, "loki_query", "") or None,
                limit=int(getattr(settings, "loki_limit", 100)),
                enabled=True,
                timeout=float(getattr(settings, "loki_timeout_seconds", 5.0)),
            )
        )

    if len(connectors) == 1:
        return base
    return ReadOnlyTelemetry(connectors)
