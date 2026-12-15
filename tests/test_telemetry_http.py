from types import SimpleNamespace

import httpx

from app.telemetry import DemoTelemetry, ReadOnlyTelemetry
from app.telemetry_http import PrometheusJSONConnector, telemetry_from_settings


def test_prometheus_connector_uses_deterministic_transport_and_provenance():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [
                        {
                            "metric": {"__name__": "http_5xx_rate", "job": "api"},
                            "value": [1700000000, "0.12"],
                        }
                    ],
                },
            },
        )

    connector = PrometheusJSONConnector(
        "http://prometheus.test",
        query='rate(http_requests_total{job="api"}[5m])',
        transport=httpx.MockTransport(handler),
        enabled=True,
    )

    observations = connector.inspect({"service": "api"})

    assert len(requests) == 1
    assert str(requests[0].url) == (
        "http://prometheus.test/api/v1/query?query="
        "rate%28http_requests_total%7Bjob%3D%22api%22%7D%5B5m%5D%29"
    )
    assert observations[0].source == "metrics"
    assert observations[0].metadata["connector"] == "prometheus-http"
    assert observations[0].metadata["access"] == "read-only"
    assert '"value":[1700000000,"0.12"]' in observations[0].detail


def test_prometheus_connector_is_offline_by_default():
    def fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError("disabled connector attempted an HTTP request")

    connector = PrometheusJSONConnector(
        "http://would-not-be-called.test",
        query="up",
        transport=httpx.MockTransport(fail_if_called),
    )

    assert connector.inspect({"service": "api"}) == []


def test_settings_without_url_or_enable_keep_demo_telemetry_offline():
    class Settings:
        prometheus_url = ""
        prometheus_enabled = True

    telemetry = telemetry_from_settings(Settings())

    assert isinstance(telemetry, DemoTelemetry)
    assert telemetry.inspect({"service": "notification-api"})
    assert telemetry.inspect({"service": "api"}) == []


def test_settings_require_explicit_enable_and_url_for_composition():
    class Settings:
        prometheus_url = "http://prometheus.test"
        prometheus_enabled = True
        prometheus_query = "up"
        prometheus_timeout_seconds = 2

    telemetry = telemetry_from_settings(Settings())

    assert isinstance(telemetry, ReadOnlyTelemetry)
    assert len(telemetry.connectors) == 2
    assert telemetry.connectors[1].enabled is True


def test_external_telemetry_does_not_add_demo_observations():
    external = SimpleNamespace(seed_demo=False)
    offline = telemetry_from_settings(external)
    assert offline.inspect({"service": "notification-api"}) == []
    external.prometheus_url = "http://localhost:9090"
    external.prometheus_enabled = True
    live = telemetry_from_settings(external)
    assert [connector.name for connector in live.connectors] == ["prometheus-http"]
    assert DemoTelemetry().inspect({"service": "previously-unseen"}) == []
