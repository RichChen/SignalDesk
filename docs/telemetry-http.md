# HTTP telemetry connector

`app.telemetry_http.PrometheusJSONConnector` is a small, read-only adapter for
the Prometheus instant-query JSON API. It is opt-in and defaults to
`enabled=False`, so the application remains fixture-backed and offline until a
caller explicitly injects a URL and enables it.

The adapter accepts an `httpx` transport, which makes tests deterministic and
allows callers to supply a controlled HTTP boundary. It emits
`TelemetryObservation` values with `connector=prometheus-http` and
`access=read-only` provenance. It has no mutation method and only performs a
GET request to `/api/v1/query`.

Loki-style adapters can follow the same one-operation boundary and observation
shape without changing the `ReadOnlyTelemetry` composition contract.
