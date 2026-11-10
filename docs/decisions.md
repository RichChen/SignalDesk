# Architecture decisions

## Decision 1: SignalDesk owns the product workflow

SignalDesk is the user-facing application. It owns incident intake, RAG over operational knowledge, long-term incident memory, multi-agent investigation, approvals, postmortems, and operator UX.

The existing GRPO and coding-agent-harness projects remain the places for model training, generic runtime experiments, sandboxing, and benchmark methodology. SignalDesk consumes their traces and evaluation ideas but does not duplicate a generic coding-agent runtime.

## Decision 2: RAG is a first-class subsystem

The knowledge base will contain versioned runbooks, service ownership, dependency contracts, policy documents, prior postmortems, and agent tool specifications. Retrieval must return chunk-level provenance and version metadata.

The target implementation is hybrid retrieval: lexical matching plus embeddings, metadata filters, and a reranker. A query can retrieve both operational documents and prior incidents, but the final report must distinguish current telemetry from historical memory.

## Decision 3: Long-term memory is curated, not a transcript dump

Short-term memory is the current investigation state and evidence ledger. Long-term memory is made of approved incident lessons, recurring failure signatures, service-specific constraints, and operator decisions.

Memory lifecycle: `candidate -> verified -> approved -> active -> superseded`. A resolved incident can propose a memory, but a verifier and a human or deterministic policy must approve it before future investigations can rely on it.

## Decision 4: Use a small, typed multi-agent graph

The first multi-agent graph has five roles:

1. **Triage** — normalizes the alert or trace and sets scope.
2. **Evidence specialists** — run in parallel for telemetry, deployment, agent-policy, and knowledge retrieval.
3. **Verifier** — checks that every claim is supported by current evidence or a cited document.
4. **Synthesizer** — writes the diagnosis and uncertainty statement.
5. **Approval coordinator** — converts risky actions into a human interrupt.

Specialists return typed evidence bundles and cannot write shared memory directly. This keeps parallelism useful without creating an untraceable conversation among many agents.

## Decision 5: Framework choice

Use LangGraph for the stateful orchestration layer once the model-backed graph is introduced: parallel branches, checkpoints, streaming, and human interrupts map directly to the product workflow. Keep domain contracts, policy checks, retrieval, and persistence in ordinary Python so the core remains testable without the framework.

Use Pydantic models for every state, tool input, evidence item, memory record, and action proposal. Add a RAG framework only when it removes real ingestion or vector-store work; do not combine multiple orchestration frameworks.

## Decision 6: RSI is a bounded improvement loop

Here RSI means recursive self-improvement. SignalDesk may propose changes to prompts, retrieval policies, runbooks, memory records, or tool routing after a failed investigation. The proposal must pass replay and hidden evaluation before promotion, and a human approves changes that affect production policy.

Model-weight updates and GRPO remain in the training project. SignalDesk supplies the failure traces, replay tasks, outcome labels, and promotion gate.

## Decision 7: Promotion is gated by a ledger, not by code volume

`GATES.md` is the only route into the default path. A capability is either `passed`
(evidence file exists and the reproduction command still runs), `blocked` (an
experiment exists but did not clear its threshold), or an explicit prohibition.
`scripts/check_gates.py` and `tests/test_gates.py` enforce that default-path
modules cite `passed` gates and that every `app/*.py` module is declared.

The point is to make a negative result durable. Parallel specialists, an LLM
citation verifier, LangGraph, Temporal, and offline bandits all produced usable
code and unconvincing measurements; without a ledger, the next contributor
re-litigates them from scratch.

