import json

import httpx

from app.telemetry import DemoTelemetry, ReadOnlyTelemetry
from app.telemetry_http import telemetry_from_settings
from app.telemetry_loki import LokiJSONConnector


def _stream_response(streams):
    return httpx.Response(
        200,
        json={
            "status": "success",
            "data": {"resultType": "streams", "result": streams},
        },
    )


def test_loki_connector_is_offline_by_default():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise AssertionError("disabled connector attempted an HTTP request")

    connector = LokiJSONConnector(
        "http://would-not-be-called.test",
        query='{service="notification-api"}',
        transport=httpx.MockTransport(handler),
    )

    assert connector.inspect({"service": "notification-api"}) == []
    assert len(calls) == 0


def test_loki_connector_aggregates_one_stream_into_one_observation():
    requests = []
    long_line = "x" * 200

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _stream_response(
            [
                {
                    "stream": {"service": "notification-api", "level": "error"},
                    "values": [
                        ["1700000003000000000", "timeout waiting for template-renderer"],
                        ["1700000002000000000", long_line],
                        ["1700000001000000000", "upstream 502"],
                    ],
                }
            ]
        )

    connector = LokiJSONConnector(
        "http://loki.test",
        query='{service="notification-api"}',
        limit=3,
        transport=httpx.MockTransport(handler),
        enabled=True,
    )

    observations = connector.inspect({"service": "notification-api"})

    assert len(requests) == 1
    assert requests[0].url.path == "/loki/api/v1/query_range"
    assert requests[0].url.params["query"] == '{service="notification-api"}'
    assert requests[0].url.params["limit"] == "3"
    assert requests[0].url.params["direction"] == "backward"
    assert len(observations) == 1
    observation = observations[0]
    assert observation.source == "logs"
    assert observation.claim == "Loki returned 3 log line(s) for notification-api"
    assert observation.confidence == 0.9
    assert observation.metadata["connector"] == "loki-http"
    assert observation.metadata["access"] == "read-only"
    assert observation.metadata["provider"] == "loki"
    assert observation.metadata["query"] == '{service="notification-api"}'
    assert observation.metadata["stream"] == {"service": "notification-api", "level": "error"}
    assert observation.metadata["line_count"] == 3
    assert observation.metadata["first_timestamp"] == "1700000003000000000"
    assert observation.metadata["last_timestamp"] == "1700000001000000000"

    detail = json.loads(observation.detail)
    assert detail["line_count"] == 3
    assert detail["first_timestamp"] == "1700000003000000000"
    assert detail["last_timestamp"] == "1700000001000000000"
    assert len(detail["samples"]) == 3
    assert all(len(sample) <= 160 for sample in detail["samples"])
    assert detail["samples"][1] == long_line[:160]


def test_loki_connector_emits_one_observation_per_non_empty_stream():
    def handler(request: httpx.Request) -> httpx.Response:
        return _stream_response(
            [
                {
                    "stream": {"service": "notification-api", "level": "error"},
                    "values": [["1700000001000000000", "boom"]],
                },
                {
                    "stream": {"service": "notification-api", "level": "info"},
                    "values": [],
                },
                {
                    "stream": {"service": "notification-api", "level": "warn"},
                    "values": [["1700000002000000000", "slow"], ["1700000003000000000", "slower"]],
                },
            ]
        )

    connector = LokiJSONConnector(
        "http://loki.test",
        query="{service=\"notification-api\"}",
        transport=httpx.MockTransport(handler),
        enabled=True,
    )

    observations = connector.inspect({"service": "notification-api"})

    assert len(observations) == 2
    assert [item.metadata["stream"]["level"] for item in observations] == ["error", "warn"]
    assert [item.metadata["line_count"] for item in observations] == [1, 2]
    assert all(item.source == "logs" for item in observations)


def test_loki_connector_returns_empty_on_unsuccessful_status():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "error", "error": "parse error"})

    connector = LokiJSONConnector(
        "http://loki.test",
        query="{service=\"notification-api\"}",
        transport=httpx.MockTransport(handler),
        enabled=True,
    )

    assert connector.inspect({"service": "notification-api"}) == []


def test_loki_connector_returns_empty_on_unexpected_data_shape():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "success", "data": "unexpected"})

    connector = LokiJSONConnector(
        "http://loki.test",
        query="{service=\"notification-api\"}",
        transport=httpx.MockTransport(handler),
        enabled=True,
    )

    assert connector.inspect({"service": "notification-api"}) == []


def test_loki_connector_uses_incident_query_and_requires_one():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _stream_response([])

    connector = LokiJSONConnector(
        "http://loki.test",
        transport=httpx.MockTransport(handler),
        enabled=True,
    )

    assert connector.inspect({"service": "notification-api"}) == []
    assert len(calls) == 0

    connector.inspect({"service": "notification-api", "log_query": '{app="api"}'})
    assert len(calls) == 1
    assert calls[0].url.params["query"] == '{app="api"}'


def test_read_only_telemetry_attaches_loki_provenance():
    def handler(request: httpx.Request) -> httpx.Response:
        return _stream_response(
            [
                {
                    "stream": {"service": "notification-api"},
                    "values": [["1700000001000000000", "boom"]],
                }
            ]
        )

    connector = LokiJSONConnector(
        "http://loki.test",
        query="{service=\"notification-api\"}",
        transport=httpx.MockTransport(handler),
        enabled=True,
    )
    telemetry = ReadOnlyTelemetry([connector])

    observations = telemetry.inspect({"service": "notification-api"})

    assert len(observations) == 1
    assert observations[0].metadata["connector"] == "loki-http"
    assert observations[0].metadata["access"] == "read-only"
    assert observations[0].metadata["provider"] == "loki"


def test_settings_without_loki_keep_demo_telemetry_offline():
    class Settings:
        pass

    telemetry = telemetry_from_settings(Settings())

    assert isinstance(telemetry, DemoTelemetry)


def test_settings_with_loki_compose_read_only_telemetry():
    class Settings:
        loki_url = "http://loki.test"
        loki_enabled = True
        loki_query = "{service=\"notification-api\"}"
        loki_timeout_seconds = 2
        loki_limit = 25

    telemetry = telemetry_from_settings(Settings())

    assert isinstance(telemetry, ReadOnlyTelemetry)
    assert len(telemetry.connectors) == 2
    assert isinstance(telemetry.connectors[0], DemoTelemetry)
    assert telemetry.connectors[1].name == "loki-http"
    assert telemetry.connectors[1].enabled is True
    assert telemetry.connectors[1].limit == 25
    assert telemetry.connectors[1].timeout == 2


def test_settings_with_loki_disabled_do_not_compose_connector():
    class Settings:
        loki_url = "http://loki.test"
        loki_enabled = False
        loki_query = "{service=\"notification-api\"}"

    telemetry = telemetry_from_settings(Settings())

    assert isinstance(telemetry, DemoTelemetry)
