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

Start with the engineer who receives an email-service alert at shift change. In the recorded checkout incident, the metric shortlist points to email and shipping. Open the run, request the linked-service check, and show the captured calls from checkout to email. Checkout ranked fourth on metrics and appears in 142 distinct traced requests in the alert window. The incoming engineer can inspect a parent and child span from one of those requests and copy the finding into the handoff.

Explain when you would spend that extra query. In a locked set of 16 other incidents, the first two metric candidates already covered the injected service in 15. The trace check added 16 logical queries and covered the same 15 incidents. This motivated an operator-triggered check. The investigation stores its timeline and hash-chained evidence, and the action executor separately enforces approval before remediation. [Desk walkthrough](candidate-discovery.md) · [Recorded evaluation](../experiments/rcaeval/candidate_discovery/RESULTS.md)

