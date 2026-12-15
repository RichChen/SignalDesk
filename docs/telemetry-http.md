# HTTP telemetry connector

`app.telemetry_http.PrometheusJSONConnector` is a small, read-only adapter for
the Prometheus instant-query JSON API. It is opt-in and defaults to
`enabled=False`, so the application remains fixture-backed and offline until a
caller explicitly injects a URL and enables it.

The application reads `SIGNALDESK_PROMETHEUS_URL`,
`SIGNALDESK_PROMETHEUS_ENABLED`, and the optional query and timeout settings.
The URL and an explicit `true` enable flag are both required before the
connector is composed into `InvestigationEngine`. Set `SIGNALDESK_SEED_DEMO=0`
when replaying external incidents or collecting live telemetry. In that mode the
engine uses only configured connectors and returns an empty observation list
when none are enabled. In demo mode, fixture observations are available for
the notification-api and search-index services.

The adapter accepts an `httpx` transport, which makes tests deterministic and
allows callers to supply a controlled HTTP boundary. It emits
`TelemetryObservation` values with `connector=prometheus-http` and
`access=read-only` provenance. It has no mutation method and only performs a
GET request to `/api/v1/query`.

Loki-style adapters can follow the same one-operation boundary and observation
shape without changing the `ReadOnlyTelemetry` composition contract.

## Loki-style connector

`app.telemetry_loki.LokiJSONConnector` follows the same opt-in boundary for
Loki's log query API. It is disabled by default and is composed only when both
`SIGNALDESK_LOKI_URL` and an explicit `SIGNALDESK_LOKI_ENABLED=true` are
present; `SIGNALDESK_LOKI_QUERY`, `SIGNALDESK_LOKI_LIMIT`, and
`SIGNALDESK_LOKI_TIMEOUT_SECONDS` are optional. With the flag off the connector
returns no observations and sends no request.

The adapter performs only `GET /loki/api/v1/query_range` (with `query`,
`limit`, and `direction=backward`). Each returned stream is aggregated into a
single `logs` observation that carries the line count, first/last timestamps,
and up to three truncated sample lines, so a broad query cannot flood the
evidence chain. Its provenance (`connector=loki-http`, `access=read-only`,
`provider=loki`) matches the Prometheus connector and composes through the same
`ReadOnlyTelemetry` wrapper. Production integration still requires
authentication, tenant routing, and rate limiting before it can be enabled
outside tests.

