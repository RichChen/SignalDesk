# Deterministic Loki connector end-to-end replay

This replay drives `LokiJSONConnector` with `httpx.MockTransport`, injects it
through `ReadOnlyTelemetry` (composed with the offline `DemoTelemetry` fixture)
into `InvestigationEngine`, and calls the real
`GET /api/incidents/{id}/evidence/review` handler through an in-process ASGI
client. The deterministic provider is used for synthesis. No model API, socket,
or external network is used.

## Result

The replay is covered by the connector test suite. Running
`python experiments/connectors/loki_e2e_replay.py` produces a fresh summary.

| Metric | Expected |
|---|---:|
| Mock Loki requests | 1 |
| Log streams in the mock response | 2 |
| Evidence records (two log streams, runbook and synthesis) | 4 |
| Loki evidence records (one per stream) | 2 |
| Connector/access provenance present | true |
| Evidence chain valid | true |
| Evidence records checked | 4 |
| GET review evidence records | 4 |
| Review status before approval | abstain |
| Investigation run status | AWAITING_APPROVAL |
| Pending action | `schedule_followup` |
| Approval events | 1 |
| External network requests | 0 |

The Loki evidence content hash is
`8218a227888869bf81e79bad58e34511c2237888bf96fccb0858384ae69f327a`
(SHA-256 of the aggregated stream detail) and the hash-chain digest is verified
against the persisted evidence payload. The connector request is
`GET http://loki.replay/loki/api/v1/query_range?query=%7Bservice%3D%22notification-api%22%7D&limit=100&direction=backward`,
sent entirely through the mock transport.

The replay does not measure Loki availability, authentication, tenant routing,
rate limiting, malformed-provider recovery, semantic diagnosis quality, or
approval execution. Its fixed clock and fixture payload deliberately test
provenance, per-stream aggregation, and state transitions rather than
production timing.
