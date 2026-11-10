"""Small, opt-in Loki-style HTTP JSON log connector.

The adapter mirrors :mod:`app.telemetry_http` so the demo continues to use
deterministic fixtures.  A transport can be injected for tests or an in-process
HTTP client.  No network request is made while the connector is disabled (the
default).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx

from app.telemetry import TelemetryObservation


class LokiJSONConnector:
    """Read one Loki ``query_range`` response as log observations.

    Only ``inspect`` is exposed.  The connector sends a GET request to
    ``/loki/api/v1/query_range`` and expects the standard
    ``status/data/result`` JSON envelope.  Every returned stream is aggregated
    into a single observation so a broad query cannot flood the evidence chain.
    ``transport`` is useful for deterministic tests, while ``enabled=False``
    keeps the default completely offline.
    """

    name = "loki-http"

    def __init__(
        self,
        base_url: str,
        *,
        query: str | None = None,
        limit: int = 100,
        transport: httpx.BaseTransport | None = None,
        enabled: bool = False,
        timeout: float = 5.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.query = query
        self.limit = limit
        self.transport = transport
        self.enabled = enabled
        self.timeout = timeout

    def inspect(self, incident: dict[str, Any]) -> Sequence[TelemetryObservation]:
        """Query Loki without changing provider state."""

        if not self.enabled:
            return []

        selected_query = incident.get("log_query") or self.query
        if not selected_query:
            return []

        with httpx.Client(
            base_url=self.base_url,
            transport=self.transport,
            timeout=self.timeout,
        ) as client:
            response = client.get(
                "/loki/api/v1/query_range",
                params={
                    "query": selected_query,
                    "limit": self.limit,
                    "direction": "backward",
                },
            )
            response.raise_for_status()
            payload = response.json()

        if not isinstance(payload, dict) or payload.get("status") != "success":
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
            labels = result.get("stream")
            if not isinstance(labels, dict):
                labels = {}
            values = result.get("values")
            if not isinstance(values, list):
                continue

            timestamps: list[str] = []
            lines: list[str] = []
            for value in values:
                if not isinstance(value, list) or len(value) < 2:
                    continue
                timestamps.append(str(value[0]))
                lines.append(str(value[1]))
            if not lines:
                continue

            line_count = len(lines)
            first_timestamp = timestamps[0]
            last_timestamp = timestamps[-1]
            samples = [line[:160] for line in lines[:3]]
            detail = json.dumps(
                {
                    "first_timestamp": first_timestamp,
                    "labels": labels,
                    "last_timestamp": last_timestamp,
                    "line_count": line_count,
                    "samples": samples,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            target = (
                labels.get("service")
                or labels.get("app")
                or labels.get("job")
                or incident.get("service")
                or "unknown stream"
            )
            observations.append(
                TelemetryObservation(
                    source="logs",
                    claim=f"Loki returned {line_count} log line(s) for {target}",
                    detail=detail,
                    confidence=0.9,
                    metadata={
                        "connector": self.name,
                        "access": "read-only",
                        "provider": "loki",
                        "query": selected_query,
                        "stream": labels,
                        "line_count": line_count,
                        "first_timestamp": first_timestamp,
                        "last_timestamp": last_timestamp,
                    },
                )
            )
        return observations
