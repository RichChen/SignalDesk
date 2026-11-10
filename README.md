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

The default run is offline and deterministic. If all `SIGNALDESK_LLM_BASE_URL`, `SIGNALDESK_LLM_API_KEY`, and `SIGNALDESK_LLM_MODEL` settings are present, synthesis opts into the OpenAI-compatible provider only when an investigation reaches that step. The project `.env` is ignored by Git; never commit it. The deterministic path remains the reproducible control.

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

The reproducible controls and the explicitly marked synthetic DeepSeek Flash
runs are summarized in [`experiments/SUMMARY.md`](experiments/SUMMARY.md).
The most relevant reports are [`experiments/model_ablation/HIDDEN_RESULTS.md`](experiments/model_ablation/HIDDEN_RESULTS.md), [`experiments/model_ablation/LARGER_HIDDEN_RESULTS.md`](experiments/model_ablation/LARGER_HIDDEN_RESULTS.md), [`experiments/rag/REAL_CITATION_RESULTS.md`](experiments/rag/REAL_CITATION_RESULTS.md), [`experiments/rag/CLAIM_SPAN_RESULTS.md`](experiments/rag/CLAIM_SPAN_RESULTS.md), [`experiments/rag/CLAIM_GENERALIZATION_RESULTS.md`](experiments/rag/CLAIM_GENERALIZATION_RESULTS.md), [`experiments/rag/CLAIM_RULES_RESULTS.md`](experiments/rag/CLAIM_RULES_RESULTS.md), [`experiments/rag/CLAIM_ADVERSARIAL_RESULTS.md`](experiments/rag/CLAIM_ADVERSARIAL_RESULTS.md), [`experiments/rag/NOISY_EMBEDDING_RESULTS.md`](experiments/rag/NOISY_EMBEDDING_RESULTS.md), [`experiments/memory/SEMANTIC_RESULTS.md`](experiments/memory/SEMANTIC_RESULTS.md), [`experiments/memory/REAL_EMBEDDING_RESULTS.md`](experiments/memory/REAL_EMBEDDING_RESULTS.md), [`experiments/memory/MEMORY_CONSUMPTION_RESULTS.md`](experiments/memory/MEMORY_CONSUMPTION_RESULTS.md), [`experiments/memory/HIDDEN_MEMORY_CONSUMPTION_RESULTS.md`](experiments/memory/HIDDEN_MEMORY_CONSUMPTION_RESULTS.md), [`experiments/orchestration/DURABLE_COMPARE_RESULTS.md`](experiments/orchestration/DURABLE_COMPARE_RESULTS.md), [`experiments/rl/RESULTS.md`](experiments/rl/RESULTS.md), [`experiments/rl/OUTCOME_CLOSURE_RESULTS.md`](experiments/rl/OUTCOME_CLOSURE_RESULTS.md), and [`experiments/rl/OFFLINE_BANDIT_RESULTS.md`](experiments/rl/OFFLINE_BANDIT_RESULTS.md).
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

## Product roadmap

- **Now:** deterministic demo, webhook ingestion, persistent run history, evidence hash chain, read-only Prometheus/Loki/GitHub connector provenance, memory/citation review, approval gate, SSE trace, a polished dashboard, and a gate ledger enforced by CI.
- **Next:** a cross-family claim-verifier holdout, Postgres + pgvector, multi-tenant API keys, runbook DAGs, and post-incident review generation.
- **Later:** evaluation sets for investigation quality, replayable failures, connector sandboxing, and approval-gated remediation with a policy engine.

