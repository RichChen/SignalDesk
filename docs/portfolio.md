# Portfolio framing

## One-line pitch

**SignalDesk is an evidence-first AgentOps copilot that investigates service alerts and agent traces with read-only telemetry, produces a hash-chained diagnosis, and pauses at a human approval gate before any operational action.**

## Resume-ready project bullet

- Built SignalDesk, a FastAPI AgentOps copilot with durable SQLite event storage, background investigation runs, agent-trace ingestion, RAG over versioned runbooks and postmortems, deterministic detection for prompt injection/tool loops/policy denials, SSE progress streaming, and SHA-256 hash-chained evidence; added a policy gate that turns remediation into auditable human approvals and a dependency-free dashboard for offline demos.

## Why it complements the other projects

| Existing work | SignalDesk adds |
|---|---|
| GRPO training for multi-turn coding agents | A product workflow with a concrete user and business outcome |
| Coding-agent harness, sandbox, replay, and evaluation | Durable application state, approvals, incident lifecycle, and operator-facing UI |
| Current work does not yet include a deployable user-facing Agent product | RAG grounding, long-term operational memory, incident lifecycle, approvals, and an operator-facing UI |

## Suggested interview story

Start with the safety boundary: an incident agent should be useful before it is autonomous. SignalDesk therefore makes every claim traceable to an observation or a cited knowledge chunk, keeps telemetry connectors read-only, and requires an approval before proposing a mutation. From there, explain how the worker can be replayed because the timeline and evidence are persisted, how RAG grounds the investigation in versioned runbooks and postmortems, and how the same seams can move from SQLite/demo adapters to Postgres, Prometheus/Loki, and a queue without changing the product contract.

