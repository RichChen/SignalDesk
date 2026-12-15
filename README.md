# SignalDesk

**V2 portfolio release · 2026-12-10.** Start with the [installation and demo guide](releases/README.md) or the [Chinese interview card](docs/showcase-card.md).

Evidence-first incident response copilot for small engineering teams.

SignalDesk turns an alert into a reviewable investigation: it normalizes the event, checks read-only telemetry adapters, retrieves the most relevant runbook, builds an immutable evidence chain, and proposes risk-gated actions for a human to approve. The default demo is deterministic and runs without an LLM API key.

## What the next on-call engineer sees

An alert can implicate several services at once. Open a SignalDesk handoff to see which investigation produced the findings, how each candidate's measurements changed, and what the previous shift still needs to check. The same view records whether anyone has approved or executed an action. A link pins the incident and investigation so the incoming operator can reopen that record after a later investigation starts.

The design borrows public patterns from projects such as [Smokejumper](https://github.com/artinrexhepii/smokejumper), [Incident Commander](https://github.com/giammbo/incident-commander), and [Opsrun](https://github.com/Leo-Galli/opsrun), while keeping this repository self-contained and independently implemented.

## Demo flow

Run the local desk with two recorded alerts to try candidate discovery during a shift handoff.

```powershell
python -m scripts.handoff_demo --discovery
```

Open an investigation link printed by the launcher. Select **Check linked services** to inspect the captured requests and copy the result for the next shift. [Demo and source recordings](docs/candidate-discovery.md)

Open the [candidate discovery handoff](docs/candidate-discovery.html) to follow a metric alert to a directly connected service. Each proposed addition includes the caller, callee, matching request count, and an example span pair. The [walkthrough](docs/candidate-discovery.md) explains how to read the list.

To generate the same handoff for a local RCAEval recording, install PyArrow in the Python environment used for SignalDesk and run:

```powershell
python -m scripts.discover_candidates --metrics metrics.parquet --traces traces.parquet --output handoff.html
```

The [offline span handoff](docs/span-handoff.html) shows two recorded checkout and email incidents with request coverage, timing, and a separate answer key. See the [operator walkthrough](docs/span-handoff.md).

The [frozen V1 source archive and restoration notes](releases/README.md) preserve the original two-case demo. The [V2 handoff walkthrough](docs/v2-handoff.md) adds a Train Ticket case in which a falling latency percentile initially points to the wrong service.

```powershell
python -m scripts.handoff_demo --v2
```

Open the link printed by the command. The handoff identifies the measured change, checks a second signal in the same time window, and records which request outcomes are still unknown. The [held-out evaluation](experiments/rcaeval/direction/README.md) compares the rule with an equal-query control.

To try the on-call handoff with two public RCAEval incidents, run the command below from the repository root after installing SignalDesk.

```powershell
python -m scripts.handoff_demo
```

Open the Sock Shop link printed in the terminal. Compare the two latency shifts, read why the investigation stopped, and copy the handoff for the incoming operator. The Train Ticket link shows the same workflow reaching human review. Both cases use recorded metric summaries and a temporary local database. The walkthrough runs without an API key or a dataset download. See the [Chinese walkthrough](docs/demo-runbook.md).

For the action approval and execution walkthrough, use the seeded incidents in the standard dashboard.

1. Open the dashboard and select the seeded `notification-api` error storm.
2. Click **Start investigation**.
3. Watch the run move through triage, telemetry, runbook retrieval, synthesis, and policy gate.
4. Inspect the evidence cards and hash-chain status.
5. Approve the proposed action. The high-risk `pause_rollout` correctly waits for a second distinct approver; use the seeded `search-index` fixture to see a low-risk action complete in the simulated executor.

The default run is offline and deterministic. If all `SIGNALDESK_LLM_BASE_URL`, `SIGNALDESK_LLM_API_KEY`, and `SIGNALDESK_LLM_MODEL` settings are present, synthesis opts into the OpenAI-compatible provider only when an investigation reaches that step. The project `.env` is ignored by Git; never commit it. The deterministic path remains the reproducible control.

For a fixed 90-second walkthrough, see [`docs/demo-runbook.md`](docs/demo-runbook.md). For resume-ready outcomes and wording, see [`docs/showcase-card.md`](docs/showcase-card.md).

For a browser-free acceptance check, run `\.venv-lg\Scripts\python.exe scripts/demo_smoke.py` (or pass `--mode sandbox` / `--mode canary`). It uses a temporary SQLite database and never contacts an external system.

For the complete action-safety rehearsal, run `\.venv-lg\Scripts\python.exe scripts/simulation_scenarios.py`. It covers approval deferral, execution, retry, rollback replay, and stale lease fencing with a stable `artifact_hash`.

## What is demo-grade today

The API persists incidents, investigation runs, evidence, approvals, trace findings and postmortem inputs. The offline demo uses fixture telemetry, an in-process worker, SQLite, lexical and TF-IDF runbook retrieval, and a simulated executor. An action proposal requires at least one accepted citation. When all citations are missing or rejected, the run ends as `ABSTAINED` and the timeline records the reason. The optional abstention policy adds checks for low confidence and explicit refusals. Authentication is configurable.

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
# From the repository root:
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
uvicorn app.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). API documentation is available at `/docs`.

To run the local CI checks without starting a server (the pytest step uses a temporary SQLite
database so old demo data cannot contaminate the result):

```powershell
python scripts/ci_local.py
```

## MCP client (read-only)

SignalDesk exposes a **read-only** MCP server over stdio (newline-delimited JSON-RPC, no extra `mcp` package). Tools: `search_runbooks`, `get_incident_handoff`, `verify_evidence_chain`, `generate_postmortem`, `list_incidents`. Nothing in this surface approves actions or executes remediation.

```powershell
.\.venv-lg\Scripts\python.exe -m app.mcp_server
```

### Cursor

Add to MCP settings (`.cursor/mcp.json` or the Cursor MCP UI):

```json
{
  "mcpServers": {
    "signaldsk": {
      "command": "D:/crq/src/new-project/.venv-lg/Scripts/python.exe",
      "args": ["-m", "app.mcp_server"],
      "cwd": "D:/crq/src/new-project",
      "env": {
        "SIGNALDESK_DB_PATH": "./data/signaldsk.db"
      }
    }
  }
}
```

### Claude Code

```json
{
  "mcpServers": {
    "signaldsk": {
      "command": "D:/crq/src/new-project/.venv-lg/Scripts/python.exe",
      "args": ["-m", "app.mcp_server"],
      "cwd": "D:/crq/src/new-project"
    }
  }
}
```

Point `SIGNALDESK_DB_PATH` at the same SQLite (or Postgres DSN) the API uses so tools see live incidents.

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

- `app/telemetry.py` — a read-only connector protocol with provenance; the default remains the deterministic demo adapter.
- `app/telemetry_http.py` / `app/telemetry_loki.py` — opt-in Prometheus and Loki read-only adapters; both require an explicit URL plus enable flag and make zero network requests otherwise.
- `app/retrieval.py` — the current transparent retrieval baseline; the production path is hybrid BM25 + embeddings + metadata filters + reranking with citations.
- `app/investigator.py` — explicit investigation state machine and evidence emission.
- `app/db.py` — durable incidents, runs, timeline events, evidence, connector metadata, and approvals.
- `app/evidence_review.py` — a read-only projection that reports per-evidence connector provenance, content-hash and chain-link validity without mutating anything.
- `app/main.py` — FastAPI transport, SSE trace, and static dashboard hosting.
- `GATES.md` + `scripts/check_gates.py` — the promotion ledger: a module may sit on the default path only when it cites a `passed` gate whose evidence file exists. `pytest` fails when the ledger drifts.

## Gates: what may reach the default path

[`GATES.md`](GATES.md) is the single promotion credential. Every capability is either a `passed` gate with a reproducible evidence file, a `blocked` gate that has experiments but no clearance, or an explicit design prohibition. `scripts/check_gates.py` (also executed by `tests/test_gates.py`) enforces three rules:

- a module on the default path must cite at least one `passed` gate;
- every `passed` gate's evidence file and reproduction script must exist;
- every `app/*.py` module must be declared either on the default path or as a non-default capability, so new behaviour cannot be added without naming the gate behind it.

This is deliberate: the measured results are mostly negative (parallel specialists add latency without quality, LangGraph matches the explicit FSM, deterministic claim rules collapse from `1.0` to `0.60` on an independent holdout), so the ledger records why those paths stay off by default instead of letting code volume imply readiness.

## Evidence from bounded experiments

The [RCAEval pilot](experiments/rcaeval/README.md) uses blinded telemetry from
24 public fault-injection cases. A direct anomaly ranking identified the root
service in 23 cases. The queue worker with a deterministic evidence rule
answered 22 correctly and abstained twice. Querying a second time window on
the two uncertain cases did not change either decision.

The reproducible controls and the explicitly marked synthetic DeepSeek Flash
runs are summarized in [`experiments/SUMMARY.md`](experiments/SUMMARY.md).
The most relevant reports are [`experiments/model_ablation/HIDDEN_RESULTS.md`](experiments/model_ablation/HIDDEN_RESULTS.md), [`experiments/model_ablation/LARGER_HIDDEN_RESULTS.md`](experiments/model_ablation/LARGER_HIDDEN_RESULTS.md), [`experiments/rag/REAL_CITATION_RESULTS.md`](experiments/rag/REAL_CITATION_RESULTS.md), [`experiments/rag/CLAIM_SPAN_RESULTS.md`](experiments/rag/CLAIM_SPAN_RESULTS.md), [`experiments/rag/CLAIM_GENERALIZATION_RESULTS.md`](experiments/rag/CLAIM_GENERALIZATION_RESULTS.md), [`experiments/rag/CLAIM_RULES_RESULTS.md`](experiments/rag/CLAIM_RULES_RESULTS.md), [`experiments/rag/CLAIM_ADVERSARIAL_RESULTS.md`](experiments/rag/CLAIM_ADVERSARIAL_RESULTS.md), [`experiments/rag/NOISY_EMBEDDING_RESULTS.md`](experiments/rag/NOISY_EMBEDDING_RESULTS.md), [`experiments/memory/SEMANTIC_RESULTS.md`](experiments/memory/SEMANTIC_RESULTS.md), [`experiments/memory/REAL_EMBEDDING_RESULTS.md`](experiments/memory/REAL_EMBEDDING_RESULTS.md), [`experiments/memory/MEMORY_CONSUMPTION_RESULTS.md`](experiments/memory/MEMORY_CONSUMPTION_RESULTS.md), [`experiments/memory/HIDDEN_MEMORY_CONSUMPTION_RESULTS.md`](experiments/memory/HIDDEN_MEMORY_CONSUMPTION_RESULTS.md), [`experiments/orchestration/DURABLE_COMPARE_RESULTS.md`](experiments/orchestration/DURABLE_COMPARE_RESULTS.md), [`experiments/rl/RESULTS.md`](experiments/rl/RESULTS.md), [`experiments/rl/OUTCOME_CLOSURE_RESULTS.md`](experiments/rl/OUTCOME_CLOSURE_RESULTS.md), [`experiments/rl/OFFLINE_BANDIT_RESULTS.md`](experiments/rl/OFFLINE_BANDIT_RESULTS.md), [`experiments/rl/BOUNDED_POLICY_EVAL.md`](experiments/rl/BOUNDED_POLICY_EVAL.md), and [`experiments/rl/FAMILY_HOLDOUT_EVAL.md`](experiments/rl/FAMILY_HOLDOUT_EVAL.md).
They show why RAG remains a first-class path. On the original citation fixture a
free-form LLM verifier did not improve strict precision; on the independent 200
claim holdout it cuts unsupported false-accepts from `0.2844` to `0.0092` while
its own accuracy stays at `0.8750`, below the `0.9` bar, in a single run against
a same-family fixture. A cross-family read of 100 sampled cases agreed with the
labels on 92 of them and disagreed in a way that exposed **label defects rather
than judge errors**: 19 of 200 labels were adjudicated by the owner under five
written rules, and with those corrections the arm scores `0.9600` — but on the
100 cases no cross-family judge ever saw, the frozen labels give `0.8800`, which
is the number without a selection effect. It stays opt-in until
[`GATES.md`](GATES.md) G-23 clears its latency and cost conditions.
The memory safety gate is documented in
[`experiments/memory/SAFETY_GATE_RESULTS.md`](experiments/memory/SAFETY_GATE_RESULTS.md).
Its 100-case offline productization replay is documented in
[`experiments/memory/SAFETY_REPLAY_RESULTS.md`](experiments/memory/SAFETY_REPLAY_RESULTS.md).
The read-only evidence projection is documented in
[`docs/evidence-review.md`](docs/evidence-review.md).
The opt-in Prometheus JSON adapter is documented in
[`docs/telemetry-http.md`](docs/telemetry-http.md); it is disabled by default
and tested with an injected HTTP transport.
The first productized DeepSeek memory/evidence review run is documented in
[`experiments/productization/MEMORY_REVIEW_EVAL.md`](experiments/productization/MEMORY_REVIEW_EVAL.md).
The deterministic connector-to-review replay is documented in
[`experiments/connectors/CONNECTOR_E2E_REPLAY.md`](experiments/connectors/CONNECTOR_E2E_REPLAY.md).
The run-level replay artifact contract is documented in
[`docs/replay.md`](docs/replay.md).
Verified postmortems can be archived without a model call with
`python scripts/export_postmortem.py`; the contract and overwrite behavior are documented in
[`docs/postmortem.md`](docs/postmortem.md).
The pre-RL experiment and module risk audit is documented in
[`docs/experiment-risk-audit.md`](docs/experiment-risk-audit.md).
The one-shot claim review packet and frozen-input manifest are documented in
[`docs/claim-review-packet.md`](docs/claim-review-packet.md).
The staging connector replay and Postgres operations runbook are documented in
[`docs/telemetry-staging.md`](docs/telemetry-staging.md) and
[`docs/postgres-operations.md`](docs/postgres-operations.md).

## Product roadmap

- **Now:** deterministic demo, webhook ingestion, persistent run history, evidence hash chain, read-only Prometheus/Loki/GitHub provenance, Loki staging replay, memory/citation review, approval-gated sandbox/canary rehearsal, SSE trace, liveness/readiness probes, replay artifacts, a fixed recovery matrix with failure injection, a polished dashboard, Postgres operations smoke, bounded offline policy evaluation, a family-disjoint synthetic transfer/safety probe, and a gate ledger enforced by CI.
The current portfolio release freezes the operator workflow. See the release guide for the policy-learning restart criteria.
- **Later:** add a real connector or controlled action canary only when a concrete use case and safe credentials exist; until then, keep run-version fencing, external side-effect controls, offline policy learning, GRPO, unrestricted multi-agent execution, and Temporal defaultization deferred.

