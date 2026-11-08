# Portfolio framing

## One-line pitch

**SignalDesk is an evidence-first AgentOps copilot that investigates service alerts and agent traces with read-only telemetry, produces a hash-chained diagnosis, and pauses at a human approval gate before any operational action.**

## Resume-ready project bullet

- Built SignalDesk, a FastAPI AgentOps copilot with durable SQLite event storage, background investigation runs, agent-trace ingestion, deterministic detection for prompt injection/tool loops/policy denials, lexical runbook retrieval, SSE progress streaming, and SHA-256 hash-chained evidence; added a policy gate that turns remediation into auditable human approvals and a dependency-free dashboard for offline demos.

## Why it complements the other projects

| Existing work | SignalDesk adds |
|---|---|
| GRPO training for multi-turn coding agents | A product workflow with a concrete user and business outcome |
| Coding-agent harness, sandbox, replay, and evaluation | Durable application state, approvals, incident lifecycle, and operator-facing UI |
| EchoMind routing, memory, retrieval, and LLM-as-judge | A non-support domain with operational evidence, uncertainty, and safe action boundaries |

## Suggested interview story

Start with the safety boundary: an incident agent should be useful before it is autonomous. SignalDesk therefore makes every claim traceable to an observation, keeps telemetry connectors read-only, and requires an approval before proposing a mutation. From there, explain how the worker can be replayed because the timeline and evidence are persisted, and how the same seams can move from SQLite/demo adapters to Postgres, Prometheus/Loki, and a queue without changing the product contract.

