# SignalDesk

**English** · [中文](README.zh-CN.md) · [![CI](https://github.com/RichChen/SignalDesk/actions/workflows/ci.yml/badge.svg)](https://github.com/RichChen/SignalDesk/actions/workflows/ci.yml)

Evidence-first AI incident investigation and approval backend (**FastAPI + PostgreSQL / SQLite + Redis**).

SignalDesk converts microservice alerts and AgentOps runtime anomalies (`POST /api/traces/ingest`) into reviewable, auditable, human-approved tickets: an explicit 5-step state machine gathers telemetry, retrieves runbooks, builds a SHA-256 hash-chained evidence trail, streams progress via SSE, exposes read-only tools over MCP, and gates high-risk remediation behind dual human approval. The default demo is deterministic and runs offline without an LLM API key.

## Architecture

```mermaid
flowchart LR
  Alert["Alert Webhook / Agent Trace"] --> API["FastAPI API + Idempotency-Key"]
  API --> Redis["Optional Redis Lua Rate Limit & Read Cache"]
  API --> DB[("PostgreSQL / SQLite Durable Queue")]
  DB -->|"CAS Claim + Heartbeat Lease"| Worker["Investigation Worker"]
  Worker --> FSM["5-Step Explicit FSM"]
  FSM --> Telemetry["Read-only Telemetry Adapters"]
  FSM --> RAG["Runbook Retrieval"]
  FSM --> Hash["SHA-256 Evidence & Audit Chain"]
  FSM --> Gate["Policy Gate + Dual Approval"]
  Hash --> SSE["Dashboard + SSE Progress Stream"]
  DB --> MCP["Read-only MCP Server (stdio JSON-RPC)"]
```

## Key Capabilities

| Area | Implementation | Code |
| --- | --- | --- |
| Explicit 5-step FSM | Orchestrates `triage → telemetry → runbook retrieval → synthesis → policy gate`; compared against a LangGraph adapter across 6 failure-injection points with equivalent recovery and fewer dependencies. | [`app/investigator.py`](app/investigator.py), [`experiments/orchestration/DURABLE_COMPARE_RESULTS.md`](experiments/orchestration/DURABLE_COMPARE_RESULTS.md) |
| SSE progress streaming | Streams investigation step events end-to-end to the dashboard with Bearer auth support and polling fallback on disconnect. | [`app/main.py`](app/main.py), [`frontend/app.js`](frontend/app.js) |
| Read-only MCP Server | Zero-extra-dependency stdio JSON-RPC server exposing 5 read-only tools (`search_runbooks`, `get_incident_handoff`, `verify_evidence_chain`, `generate_postmortem`, `list_incidents`) for Cursor / Claude Code. | [`app/mcp_server.py`](app/mcp_server.py) |
| Durable queue & idempotency | SQLite/PostgreSQL job queue with CAS claiming, heartbeat leases, stale-lease fencing, `Idempotency-Key` write deduplication, and pooled Postgres connections. | [`app/queue.py`](app/queue.py), [`app/worker.py`](app/worker.py), [`app/idempotency.py`](app/idempotency.py), [`app/db_pool.py`](app/db_pool.py) |
| Optional Redis rate limit & cache | Opt-in Redis Lua token-bucket shared rate limiter and short-TTL read cache with automatic fallback to in-process memory when Redis is unavailable. | [`app/redis_backend.py`](app/redis_backend.py), [`app/ratelimit.py`](app/ratelimit.py) |
| Human-in-the-loop & audit chain | High-risk actions require two distinct approvers; evidence and timeline records are linked with a verifiable SHA-256 hash chain; uncited proposals abstain (`ABSTAINED`). | [`app/evidence_review.py`](app/evidence_review.py), [`app/citation_gate.py`](app/citation_gate.py), [`app/action_executor.py`](app/action_executor.py) |
| AgentOps trace ingestion | Normalizes coding-agent / LLM traces via `POST /api/traces/ingest` and opens auditable incidents on prompt injection, repeated failing tool loops, policy denials, or budget spikes. | [`app/agentops.py`](app/agentops.py) |
| Gate ledger & CI | [`GATES.md`](GATES.md) + `scripts/check_gates.py` + pytest suite enforced in GitHub Actions so no unverified module reaches the default path. | [`GATES.md`](GATES.md), [`scripts/ci_local.py`](scripts/ci_local.py) |

## Quick Start

### 1. Run locally (offline deterministic demo, no API key required)

```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
# .\.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
uvicorn app.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) (API docs at `/docs`).

To run the full local CI checks (gate ledger, pytest suite on a temporary SQLite DB, frontend syntax check):

```bash
python scripts/ci_local.py
```

Optional integrations:
- **OpenAI-compatible LLM synthesis**: set `SIGNALDESK_LLM_BASE_URL`, `SIGNALDESK_LLM_API_KEY`, and `SIGNALDESK_LLM_MODEL` in `.env` (gitignored).
- **PostgreSQL**: install `pip install -e ".[postgres]"` and set `SIGNALDESK_DB_PATH=postgresql://...`.
- **Redis shared rate limit & cache**: install `pip install -e ".[redis]"` and set `SIGNALDESK_REDIS_URL=redis://localhost:6379/0`.

### 2. Walkthrough demos

- **Dashboard approval flow**: open the seeded `notification-api` incident → click **Start investigation** → inspect evidence cards and hash-chain verification → approve high-risk `pause_rollout` (requires a second distinct approver) or execute low-risk `search-index`.
- **Shift-handoff & candidate discovery**:
  ```bash
  python -m scripts.handoff_demo --discovery
  python -m scripts.handoff_demo --v2
  ```
- **Browser-free acceptance & safety rehearsal**:
  ```bash
  python scripts/demo_smoke.py
  python scripts/simulation_scenarios.py
  ```

See [`docs/demo-runbook.md`](docs/demo-runbook.md) and [`releases/README.md`](releases/README.md) for guided walkthroughs.

## MCP Server (Cursor / Claude Code)

SignalDesk exposes a **read-only** MCP server over stdio (`python -m app.mcp_server`). It never approves actions or executes remediation.

Example `.cursor/mcp.json` (or Claude Code MCP config):

```json
{
  "mcpServers": {
    "signaldesk": {
      "command": "/path/to/SignalDesk/.venv/bin/python",
      "args": ["-m", "app.mcp_server"],
      "cwd": "/path/to/SignalDesk",
      "env": {
        "SIGNALDESK_DB_PATH": "./data/signaldsk.db"
      }
    }
  }
}
```

Point `SIGNALDESK_DB_PATH` at the same SQLite path or PostgreSQL DSN used by the API server so MCP tools read live incidents.

## AgentOps Trace Ingestion

```json
POST /api/traces/ingest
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

## Gate Ledger & Bounded Experiments

[`GATES.md`](GATES.md) is the promotion ledger enforced by `scripts/check_gates.py` and `tests/test_gates.py`: every default-path module must cite a `passed` gate with reproducible evidence, while negative or unverified paths stay opt-in or deferred.

<details>
<summary><b>Bounded experiment reports & operational runbooks</b></summary>

- Summary of controls & synthetic runs: [`experiments/SUMMARY.md`](experiments/SUMMARY.md)
- Explicit FSM vs LangGraph crash-recovery comparison: [`experiments/orchestration/DURABLE_COMPARE_RESULTS.md`](experiments/orchestration/DURABLE_COMPARE_RESULTS.md)
- RCAEval blinded pilot & candidate discovery: [`experiments/rcaeval/README.md`](experiments/rcaeval/README.md) · [`docs/candidate-discovery.md`](docs/candidate-discovery.md)
- Retrieval, citation & claim verification ablations: [`experiments/rag/REAL_CITATION_RESULTS.md`](experiments/rag/REAL_CITATION_RESULTS.md) · [`experiments/rag/CLAIM_RULES_RESULTS.md`](experiments/rag/CLAIM_RULES_RESULTS.md)
- Memory safety gate & replay: [`experiments/memory/SAFETY_GATE_RESULTS.md`](experiments/memory/SAFETY_GATE_RESULTS.md) · [`experiments/memory/SAFETY_REPLAY_RESULTS.md`](experiments/memory/SAFETY_REPLAY_RESULTS.md)
- Operations, replay & Postgres runbooks: [`docs/postgres-operations.md`](docs/postgres-operations.md) · [`docs/replay.md`](docs/replay.md) · [`docs/telemetry-staging.md`](docs/telemetry-staging.md) · [`docs/postmortem.md`](docs/postmortem.md)

</details>

## Attribution

The incident-response workflow borrows public ideas from [Smokejumper](https://github.com/artinrexhepii/smokejumper), [Incident Commander](https://github.com/giammbo/incident-commander), and [Opsrun](https://github.com/Leo-Galli/opsrun), while remaining self-contained and independently implemented.
