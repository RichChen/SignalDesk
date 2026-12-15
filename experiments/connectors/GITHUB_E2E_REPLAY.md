# Deterministic GitHub deploy-diff connector end-to-end replay

This replay drives `GitHubDeployDiffConnector` with `httpx.MockTransport`,
injects it through `ReadOnlyTelemetry` (composed with the offline
`DemoTelemetry` fixture) into `InvestigationEngine`, and calls the real
`GET /api/incidents/{id}/evidence/review` handler through an in-process ASGI
client. The deterministic provider is used for synthesis. No model API, socket,
or external network is used.

## Result

The replay is covered by the connector test suite. Running
`python experiments/connectors/github_e2e_replay.py` produces a fresh summary.

| Metric | Expected |
|---|---:|
| Mock GitHub requests | 1 |
| Request method / target | `GET /repos/acme/notification-api/compare/v2026.11.07.2...v2026.11.07.3` |
| Commits in the mock compare response | 2 |
| Files in the mock compare response | 2 |
| Evidence records (GitHub compare, runbook and synthesis) | 3 |
| GitHub evidence records (one aggregated deploy diff) | 1 |
| Connector/access provenance present | true |
| Review provenance for the GitHub record | true |
| Evidence chain valid | true |
| Evidence records checked | 3 |
| GET review evidence records | 3 |
| Review status before approval | abstain |
| Investigation run status | AWAITING_APPROVAL |
| Pending action | `schedule_followup` |
| Approval events | 1 |
| External network requests | 0 |
| Token leaked into evidence/review | false |

The GitHub evidence content hash is
`8e9e9cf7a261e5a51f435b66727a59ab70a94dda85bff1e95e3e7e48becf82b7`
(SHA-256 of the aggregated compare detail) and the hash-chain digest is
verified against the persisted evidence payload.

## Token handling

The replay configures the connector with a synthetic token. The summary reports
three independent checks:

- `authorization_header_present` is `true`, i.e. the token was sent as
  `Authorization: Bearer <token>` on the single mock request;
- `token_leaked` is `false`: every persisted evidence row and the full review
  response are serialized with `json.dumps(..., sort_keys=True, default=str)`
  and the raw token string is asserted absent; the replay raises instead of
  printing a report if it ever appears;
- the connector never copies the token into observation `claim`, `detail`, or
  `metadata`, and the request URL contains only the repository and the refs.

## What is not verified

The replay does not measure real GitHub availability, authentication scopes,
rate limiting, response pagination (`files` is capped by the API and additional
pages are not fetched), private-repository access, compare semantics for force
pushes, or semantic diagnosis quality. Its fixed clock and fixture payload
deliberately test provenance, one-observation aggregation, and state
transitions rather than production behaviour.
