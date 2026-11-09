# Deterministic connector end-to-end replay

This replay drives `PrometheusJSONConnector` with `httpx.MockTransport`, injects
it through `ReadOnlyTelemetry` into `InvestigationEngine`, and calls the real
`GET /api/incidents/{id}/evidence/review` handler through an in-process ASGI
client. The deterministic provider is used for synthesis. No model API, socket,
or external network is used.

## Result

The replay is covered by `tests/test_connector_e2e_replay.py`. Running
`python -m experiments.connectors.connector_e2e_replay` produces a fresh summary.

| Metric | Expected |
|---|---:|
| Mock Prometheus requests | 1 |
| Evidence records | 3 |
| Connector/access metadata present | true |
| Evidence chain valid | true |
| GET review evidence records | 3 |
| Review status before approval | abstain |
| Investigation run status | AWAITING_APPROVAL |
| Pending actions | 1 |
| Approval events | 1 |

The content hash is calculated from the Prometheus evidence detail and the
hash-chain digest is verified against the persisted evidence payload. The
replay does not measure Prometheus availability, malformed-provider recovery,
semantic diagnosis quality, or approval execution. Its fixed clock and fixture
payload deliberately test provenance and state transitions rather than
production timing.
