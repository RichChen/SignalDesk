# Loki staging connector

`app.telemetry_staging.StagingLokiConnector` is a read-only staging boundary for the existing Loki adapter. It is disabled unless `enabled=True`, accepts a local or staging base URL, and sends credentials only in `Authorization` and optional `X-Scope-OrgID` headers. The default application path still uses the fixture adapter and makes zero external requests.

Each request has a bounded retry budget. Authentication failures (`401` and `403`) and ordinary client errors are recorded without retrying. Rate limiting (`429`), upstream `5xx`, `408`, `425`, transport errors, and timeouts can retry until `max_retries` is exhausted. The terminal observation records `error_class`, `status_code`, `attempts`, `retries`, and `retryable` in provenance metadata. Credentials never enter claims, details, or metadata.

`experiments/connectors/staging_loki_server.py` provides a loopback-only fake HTTP server. `tests/test_telemetry_staging.py` drives real HTTP requests through that server for authenticated `200`, `401`, `429`, upstream retry, and timeout paths. `experiments/connectors/loki_staging_replay.py` runs the successful path through `InvestigationEngine` and the evidence review API, then verifies the content hash, evidence chain, per-record provenance, and token redaction.

Run the connector harness with:

```text
python -m pytest -q tests/test_telemetry_staging.py
python -m pytest -q tests/test_loki_staging_replay.py
python experiments/connectors/loki_staging_replay.py
```

The replay is loopback-only and has no production mutation or external-network dependency.
