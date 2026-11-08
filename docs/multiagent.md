# Multi-specialist investigation

`app/multiagent.py` is the first typed specialist seam for SignalDesk. It runs metrics, logs, deploy, and agent-policy specialists in parallel, then records every bundle as evidence before a verifier produces a summary.

The implementation is deterministic and intentionally has no LLM dependency. Its purpose is to make the workflow, evidence contract, coverage metric, unsupported-claim metric, and failure propagation observable before introducing model-backed agents.

The next experiment should replace one specialist at a time with a model-backed implementation while keeping the same `EvidenceBundle` contract. Compare it with the deterministic baseline on evidence coverage, citation support, root-cause accuracy, latency, token cost, and failure propagation.

