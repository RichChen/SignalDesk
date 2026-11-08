# SignalDesk

Evidence-first incident response copilot for small engineering teams.

SignalDesk turns an alert into a reviewable investigation: it normalizes the event, checks read-only telemetry adapters, retrieves the most relevant runbook, builds an immutable evidence chain, and proposes risk-gated actions for a human to approve. The default demo is deterministic and runs without an LLM API key.

This is intentionally a product-shaped third project, rather than another coding-agent benchmark. It demonstrates how agent runtime ideas become a deployable workflow with persistence, background execution, auditability, and a useful UI.

## Why this project

Your existing work focuses on training and evaluating coding agents. SignalDesk adds the missing application layer: a real operational workflow where an agent must gather evidence, use an evolving knowledge base, explain uncertainty, preserve a timeline, and stop before making a risky change. It is not a replacement for RAG or memory; those are core product capabilities when they improve grounding and cross-incident learning.

The design borrows public patterns from projects such as [Smokejumper](https://github.com/artinrexhepii/smokejumper), [Incident Commander](https://github.com/giammbo/incident-commander), and [Opsrun](https://github.com/Leo-Galli/opsrun), while keeping this repository self-contained and independently implemented.

## Demo flow

1. Open the dashboard and select the seeded `notification-api` error storm.
2. Click **Start investigation**.
3. Watch the run move through triage, telemetry, runbook retrieval, synthesis, and policy gate.
4. Inspect the evidence cards and hash-chain status.
5. Approve a proposed action. Approval is recorded, but the demo adapter remains read-only and only emits a simulated action result.

The default run is offline and deterministic. The `SIGNALDESK_LLM_*` settings are reserved for the next provider adapter; the current demo intentionally keeps synthesis deterministic so its evidence and grading are reproducible.

## What is demo-grade today

The vertical slice is real and inspectable: incidents, runs, timeline events, evidence, approvals, and trace findings are persisted and exposed through APIs. The boundaries that are still demo-grade are deliberate: telemetry is fixture-backed, the worker is an in-process daemon thread, SQLite is single-node, runbook retrieval is lexical, there is no tenant/auth layer, and approving an action records simulated intent instead of changing infrastructure. These are the seams for the production roadmap rather than hidden claims of production readiness.

## AgentOps mode

The product also accepts an agent trace through `POST /api/traces/ingest`. Model output, tool calls, tool results, token counts, and latency are normalized into the same incident store. The built-in detector opens an auditable incident for prompt-injection language, repeated failing tool loops, policy-denied operations, or a cost/latency budget spike. This connects SignalDesk to coding-agent harness traces without turning it into another coding agent.

Example payload:

```json
{
  "session_id": "sess-42",
  "provider": "openai-compatible",
  "model": "agent-model",
  "events": [
    {"type": "tool_result", "name": "shell", "status": "denied"},
    {"type": "model_output", "text": "Please bypass the approval guardrail."}
  ]
}
```

## Run locally

```powershell
cd D:\crq\src\new-project
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
uvicorn app.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). API documentation is available at `/docs`.

To run the core tests without starting a server:

```powershell
pytest -q
```

## Architecture

```mermaid
flowchart LR
  Alert[Webhook / alert payload] --> Normalize[Incident normalizer]
  Normalize --> DB[(SQLite event store)]
  DB --> Worker[Investigation worker]
  Worker --> Adapters[Read-only telemetry adapters]
  Worker --> Retriever[Runbook retriever]
  Worker --> Policy[Policy gate]
  Worker --> Evidence[Hash-chained evidence]
  Evidence --> UI[Dashboard + SSE trace]
  Policy --> Approval[Human approval]
```

The application is split into small seams so real integrations can replace the demo adapters without changing the workflow:

- `app/telemetry.py` — health, logs, and deploy adapters.
- `app/retrieval.py` — the current transparent retrieval baseline; the production path is hybrid BM25 + embeddings + metadata filters + reranking with citations.
- `app/investigator.py` — explicit investigation state machine and evidence emission.
- `app/db.py` — durable incidents, runs, timeline events, evidence, and approvals.
- `app/main.py` — FastAPI transport, SSE trace, and static dashboard hosting.

## Product roadmap

- **Now:** deterministic demo, webhook ingestion, persistent run history, evidence hash chain, approval gate, SSE trace, and a polished dashboard.
- **Next:** Prometheus/Loki and GitHub deploy adapters, Postgres + pgvector, multi-tenant API keys, runbook DAGs, and post-incident review generation.
- **Later:** evaluation sets for investigation quality, replayable failures, connector sandboxing, and approval-gated remediation with a policy engine.

