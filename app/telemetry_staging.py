from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import Any

import httpx

from app.telemetry import TelemetryObservation


_RETRYABLE_STATUS = {408, 425, 429}


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


class StagingLokiConnector:
    """Read-only Loki connector with an auditable staging failure policy.

    The connector is disabled by default. It is intended for a local or staging
    Loki-compatible HTTP endpoint and never writes provider state. Authentication
    is sent as headers only. Successful observations and terminal failures both
    become evidence-shaped observations, so the investigation hash chain records
    what happened even when the provider is unavailable.
    """

    name = "loki-staging"

    def __init__(
        self,
        base_url: str,
        *,
        query: str | None = None,
        token: str | None = None,
        tenant: str | None = None,
        limit: int = 100,
        enabled: bool = False,
        timeout: float = 2.0,
        max_retries: int = 1,
        backoff_seconds: float = 0.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.query = query
        self.token = token
        self.tenant = tenant
        self.limit = limit
        self.enabled = enabled
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.backoff_seconds = max(0.0, float(backoff_seconds))

    def inspect(self, incident: dict[str, Any]) -> Sequence[TelemetryObservation]:
        if not self.enabled:
            return []
        selected_query = incident.get("log_query") or self.query
        if not selected_query:
            return []

        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.tenant:
            headers["X-Scope-OrgID"] = self.tenant

        attempts = 0
        last_error: dict[str, Any] | None = None
        with httpx.Client(base_url=self.base_url, timeout=self.timeout, trust_env=False) as client:
            for attempt in range(self.max_retries + 1):
                attempts = attempt + 1
                try:
                    response = client.get(
                        "/loki/api/v1/query_range",
                        params={
                            "query": selected_query,
                            "limit": self.limit,
                            "direction": "backward",
                        },
                        headers=headers,
                    )
                except httpx.TimeoutException:
                    last_error = {
                        "error_class": "timeout",
                        "status_code": None,
                        "retryable": True,
                    }
                    if attempt < self.max_retries:
                        self._backoff()
                        continue
                    break
                except httpx.RequestError:
                    last_error = {
                        "error_class": "transport",
                        "status_code": None,
                        "retryable": True,
                    }
                    if attempt < self.max_retries:
                        self._backoff()
                        continue
                    break

                status_code = response.status_code
                if 200 <= status_code < 300:
                    try:
                        payload = response.json()
                    except ValueError:
                        return [self._failure(
                            selected_query,
                            attempts,
                            "malformed_response",
                            status_code,
                            retryable=False,
                        )]
                    return self._observations(payload, selected_query, attempts, status_code)

                error_class, retryable = self._classify_status(status_code)
                last_error = {
                    "error_class": error_class,
                    "status_code": status_code,
                    "retryable": retryable,
                }
                if retryable and attempt < self.max_retries:
                    retry_after = self._retry_after(response)
                    self._backoff(retry_after)
                    continue
                break

        assert last_error is not None
        return [
            self._failure(
                selected_query,
                attempts,
                str(last_error["error_class"]),
                last_error.get("status_code"),
                retryable=bool(last_error["retryable"]),
            )
        ]

    def _observations(
        self,
        payload: Any,
        query: str,
        attempts: int,
        status_code: int,
    ) -> list[TelemetryObservation]:
        if not isinstance(payload, dict) or payload.get("status") != "success":
            return [self._failure(query, attempts, "provider_error", status_code, retryable=False)]
        data = payload.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("result"), list):
            return [self._failure(query, attempts, "malformed_response", status_code, retryable=False)]

        observations: list[TelemetryObservation] = []
        for result in data["result"]:
            if not isinstance(result, dict):
                continue
            labels = result.get("stream") if isinstance(result.get("stream"), dict) else {}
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
            target = labels.get("service") or labels.get("app") or labels.get("job") or "unknown stream"
            detail = json.dumps(
                {
                    "first_timestamp": timestamps[0],
                    "labels": labels,
                    "last_timestamp": timestamps[-1],
                    "line_count": len(lines),
                    "samples": [line[:160] for line in lines[:3]],
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            observations.append(
                TelemetryObservation(
                    source="logs",
                    claim=f"Loki returned {len(lines)} log line(s) for {target}",
                    detail=detail,
                    confidence=0.9,
                    metadata=self._metadata(
                        query=query,
                        stream=labels,
                        line_count=len(lines),
                        first_timestamp=timestamps[0],
                        last_timestamp=timestamps[-1],
                        outcome="success",
                        attempts=attempts,
                        retries=max(0, attempts - 1),
                        status_code=status_code,
                    ),
                )
            )
        return observations

    def _failure(
        self,
        query: str,
        attempts: int,
        error_class: str,
        status_code: int | None,
        *,
        retryable: bool,
    ) -> TelemetryObservation:
        detail = json.dumps(
            {
                "attempts": attempts,
                "error_class": error_class,
                "retryable": retryable,
                "status_code": status_code,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return TelemetryObservation(
            source="logs",
            claim=f"Loki staging query failed ({error_class})",
            detail=detail,
            confidence=0.0,
            metadata=self._metadata(
                query=query,
                outcome="error",
                error_class=error_class,
                retryable=retryable,
                attempts=attempts,
                retries=max(0, attempts - 1),
                status_code=status_code,
            ),
        )

    def _metadata(self, **fields: Any) -> dict[str, Any]:
        metadata = {
            "connector": self.name,
            "access": "read-only",
            "provider": "loki",
            "staging": True,
            "authenticated": bool(self.token),
        }
        if self.tenant:
            metadata["tenant"] = self.tenant
        metadata.update(fields)
        return metadata

    @staticmethod
    def _classify_status(status_code: int) -> tuple[str, bool]:
        if status_code in {401, 403}:
            return "auth", False
        if status_code == 429:
            return "rate_limit", True
        if status_code in _RETRYABLE_STATUS or 500 <= status_code <= 599:
            return "upstream", True
        return "http_error", False

    @staticmethod
    def _retry_after(response: httpx.Response) -> float:
        value = response.headers.get("Retry-After", "0")
        try:
            return max(0.0, min(float(value), 5.0))
        except (TypeError, ValueError):
            return 0.0

    def _backoff(self, retry_after: float = 0.0) -> None:
        delay = max(self.backoff_seconds, retry_after)
        if delay:
            time.sleep(delay)


__all__ = ["StagingLokiConnector"]

