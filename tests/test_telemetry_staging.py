from __future__ import annotations

import json

from app.telemetry import ReadOnlyTelemetry
from app.telemetry_staging import StagingLokiConnector
from experiments.connectors.staging_loki_server import StagingLokiServer, StagingResponse


PAYLOAD = {
    "status": "success",
    "data": {
        "result": [
            {
                "stream": {"service": "notification-api", "level": "error"},
                "values": [["1700000001", "timeout waiting for template-renderer"]],
            }
        ]
    },
}


def test_staging_loki_success_auth_and_provenance():
    def behavior(_number, path, params, headers):
        assert path == "/loki/api/v1/query_range"
        assert params["query"] == ['{service="notification-api"}']
        assert headers["authorization"] == "Bearer staging-secret"
        assert headers["x-scope-orgid"] == "tenant-a"
        return StagingResponse(payload=PAYLOAD)

    with StagingLokiServer(behavior) as server:
        connector = StagingLokiConnector(
            server.base_url,
            query='{service="notification-api"}',
            token="staging-secret",
            tenant="tenant-a",
            enabled=True,
        )
        observations = list(connector.inspect({"service": "notification-api"}))

    assert len(observations) == 1
    observation = observations[0]
    assert observation.metadata["connector"] == "loki-staging"
    assert observation.metadata["access"] == "read-only"
    assert observation.metadata["provider"] == "loki"
    assert observation.metadata["staging"] is True
    assert observation.metadata["outcome"] == "success"
    assert observation.metadata["attempts"] == 1
    assert "staging-secret" not in json.dumps(observation.__dict__, sort_keys=True)


def test_staging_loki_auth_failure_is_not_retried_and_is_auditable():
    def behavior(number, _path, _params, _headers):
        assert number == 1
        return StagingResponse(status=401, payload={"message": "unauthorized"})

    with StagingLokiServer(behavior) as server:
        connector = StagingLokiConnector(
            server.base_url,
            query="{app=\"api\"}",
            token="bad-token",
            enabled=True,
            max_retries=3,
        )
        observation = list(connector.inspect({"service": "api"}))[0]

    assert len(server.requests) == 1
    assert observation.metadata["error_class"] == "auth"
    assert observation.metadata["retryable"] is False
    assert observation.metadata["attempts"] == 1
    assert json.loads(observation.detail) == {
        "attempts": 1,
        "error_class": "auth",
        "retryable": False,
        "status_code": 401,
    }
    assert "bad-token" not in observation.detail


def test_staging_loki_retries_upstream_then_records_success():
    def behavior(number, _path, _params, _headers):
        if number == 1:
            return StagingResponse(status=503, payload={"error": "warming"})
        return StagingResponse(payload=PAYLOAD)

    with StagingLokiServer(behavior) as server:
        connector = StagingLokiConnector(
            server.base_url,
            query="{app=\"api\"}",
            enabled=True,
            max_retries=1,
        )
        observation = list(connector.inspect({"service": "api"}))[0]

    assert len(server.requests) == 2
    assert observation.metadata["outcome"] == "success"
    assert observation.metadata["attempts"] == 2
    assert observation.metadata["retries"] == 1


def test_staging_loki_rate_limit_exhaustion_is_retryable_and_auditable():
    def behavior(_number, _path, _params, _headers):
        return StagingResponse(status=429, payload={"error": "slow down"}, headers={"Retry-After": "0"})

    with StagingLokiServer(behavior) as server:
        connector = StagingLokiConnector(
            server.base_url,
            query="{app=\"api\"}",
            enabled=True,
            max_retries=2,
        )
        observation = list(connector.inspect({"service": "api"}))[0]

    assert len(server.requests) == 3
    assert observation.metadata["error_class"] == "rate_limit"
    assert observation.metadata["retryable"] is True
    assert observation.metadata["attempts"] == 3


def test_staging_loki_timeout_retries_once_then_classifies_timeout():
    def behavior(_number, _path, _params, _headers):
        return StagingResponse(delay_seconds=0.08, payload=PAYLOAD)

    with StagingLokiServer(behavior) as server:
        connector = StagingLokiConnector(
            server.base_url,
            query="{app=\"api\"}",
            enabled=True,
            timeout=0.01,
            max_retries=1,
        )
        observation = list(connector.inspect({"service": "api"}))[0]

    assert len(server.requests) == 2
    assert observation.metadata["error_class"] == "timeout"
    assert observation.metadata["retryable"] is True
    assert observation.metadata["attempts"] == 2


def test_staging_failure_is_written_as_read_only_provenance():
    def behavior(_number, _path, _params, _headers):
        return StagingResponse(status=404, payload={"error": "missing"})

    with StagingLokiServer(behavior) as server:
        observations = ReadOnlyTelemetry(
            [
                StagingLokiConnector(
                    server.base_url,
                    query="{app=\"api\"}",
                    enabled=True,
                )
            ]
        ).inspect({"service": "api"})

    assert len(observations) == 1
    assert observations[0].metadata["connector"] == "loki-staging"
    assert observations[0].metadata["access"] == "read-only"
    assert observations[0].metadata["error_class"] == "http_error"
