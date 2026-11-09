# SignalDesk architecture notes

## Workflow contract

Every investigation has a durable run record and moves through five explicit steps:

1. **Triage** normalizes the alert and records severity/scope.
2. **Telemetry** asks read-only adapters for metrics, logs, health, and deploy observations.
3. **Runbook** retrieves the closest operational procedure using service and symptom terms.
4. **Synthesis** states a diagnosis with a confidence score and links it to evidence.
5. **Policy gate** turns any mutation into a pending action that requires a human decision.

The demo worker emits timeline events as it progresses. The dashboard can consume the same stream over SSE, while the SQLite store makes a run replayable after a process restart.

## Evidence model

Each evidence record stores a claim, the underlying detail, source, confidence,
connector provenance, and a SHA-256 hash that includes the previous record hash.
This makes accidental edits detectable and gives the UI a simple integrity
check to display. The connector contract is read-only by design, while the
review API projects citation and memory decisions without mutating evidence.
This is not a replacement for a signed audit log; the next production step is
to move the chain head into a tamper-evident append-only store.

## Production seams

- Replace `Database` with Postgres repositories while keeping the domain methods.
- Replace `DemoTelemetry` with Prometheus/Loki/GitHub adapters implementing the same observation contract.
- Replace lexical retrieval with an embedding index, retaining the runbook ID and score in evidence.
- Add API-key tenant context before exposing the webhook publicly.
- Run the worker behind a queue and add a lease/idempotency key for duplicate alerts.

## AgentOps extension

Agent traces enter through the same incident store. A deterministic detector currently identifies four high-value failure shapes: prompt injection, repeated failing tool loops, policy-denied operations, and cost/latency budget spikes. Each finding becomes evidence and a pending action, so the approval boundary is shared with service incidents.

The trace schema is intentionally small enough to adapt from JSONL or OpenTelemetry. A future collector can preserve the original provider trace ID, event hashes, tool policy version, and model version without changing the incident UI.

