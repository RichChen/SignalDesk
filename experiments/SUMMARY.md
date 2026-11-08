# Fast decision experiments

These experiments are deliberately small, deterministic, and local. They decide which ideas deserve a second implementation pass; they do not claim production quality or model-quality gains.

## Reproduce

```powershell
python experiments/rag/run_experiment.py
cd experiments/memory
python run_experiment.py
pytest -q
cd ../orchestration
python -m pytest -q
python fsm_spike.py
\.venv-lg\Scripts\python.exe -m pytest -q test_langgraph_spike.py
python multiagent_ablation.py
python -m pytest -q test_multiagent_ablation.py
```

The LangGraph command is optional and uses the isolated environment created by the capability gate.

## Results

| Area | Comparison | Result | Decision |
|---|---|---|---|
| Retrieval | BM25 vs A0-RRF on 30 documents / 60 queries | Recall@5 `0.6667 -> 1.0000`; MRR `0.5833 -> 0.8333`; root-cause hit@1 `0.50 -> 0.667`; p50 about `0.25ms` | Keep A0-RRF as the next RAG baseline; replace TF-IDF with one real embedding model before claiming semantic benefit |
| Memory lifecycle | no-memory vs B0 on 30 incidents / 60 queries | factual hit `0 -> 1`; time consistency `1`; conflict resolution `1`; deletion residual `0`; p50 lookup about `0.016ms` | Keep B0 data model; next test must include semantic noise, OOD facts, stale memories, and real retrieval |
| Orchestration | dependency-free FSM | checkpoint/replay, approval resume, 3 evidence items, 3 unique citations, 10 events; 2 tests pass | Keep as reference control plane |
| Orchestration | equivalent LangGraph 1.2.20 spike | interrupt/checkpoint/resume works; 3 evidence items, 3 unique citations, 5 events; test passes | LangGraph is viable as an adapter, but no production advantage is established |
| Multi-agent | single vs parallel specialists vs parallel + verifier on 12 fixed incidents | coverage `0.667 -> 1.000`; unsupported claim `0.333 -> 0`; root-cause hit `0 -> 1`; latency units `9 -> 5` | Keep the parallel + verifier shape as a hypothesis; it still needs a model-backed replication |

## What is established

- A0-RRF improves retrieval metrics on the fixed synthetic corpus while adding negligible local latency.
- B0 lifecycle semantics are correct for approval, supersession, conflict resolution, and tombstone deletion.
- Both the explicit FSM and LangGraph can express the five-node workflow and human approval interrupt.
- On a deterministic control-flow fixture, parallel evidence specialists plus a typed verifier improve coverage and remove noisy claims.

## What is not established

- The RAG semantic arm is deterministic TF-IDF, not a real embedding model.
- Synthetic retrieval labels do not prove incident diagnosis quality.
- B0 does not prove that a language model benefits from long-term memory.
- The LangGraph spike uses an in-memory checkpointer; it does not compare durable Postgres persistence, failure injection, or operational overhead.
- The multi-agent ablation is a deterministic control-flow test, not evidence that LLM multi-agent reasoning beats a single LLM.
- The attempted real-embedding install did not finish; no real embedding metric is available yet.
- No result justifies adding a multi-agent swarm, Temporal, RSI, or RL yet.

## Next seven-workday sequence

1. **Real embedding gate (0.5–1 day).** Replace TF-IDF with one small local or hosted embedding provider, keep the exact 60 queries, and require improvement in citation precision and root-cause hit without a large latency increase.
2. **RAG evidence gate (0.5 day).** Add chunk IDs, version filters, and citation entailment checks. Stop if retrieval gains do not transfer to evidence-supported diagnosis.
3. **Memory semantic/OOD gate (1 day).** Add paraphrases, conflicting versions, stale facts, deletion probes, and unseen service names to the B0 dataset. Keep B0 only if conflict and deletion gates remain clean.
4. **Model-backed specialist ablation (1 day).** Replicate the deterministic single/parallel/verifier result with the same model, prompts, budget, and hidden incidents. Keep parallel specialists only if the coverage and verifier gains survive.
5. **Durability comparison (1–2 days).** Put the FSM and LangGraph behind the same Postgres checkpointer or workflow store, inject crashes at every node, and compare resume correctness, duplicate side effects, trace completeness, and debugging effort. Adopt LangGraph inside the workflow only if it wins this comparison.
6. **Only then evaluate Temporal (1–2 days).** Use it for long waits, retries, and cross-process recovery. Do not introduce it merely because the demo has a workflow.

## Stop conditions

- Retrieval: no end-to-end citation/root-cause improvement after the real embedding gate.
- Memory: any deletion residual, stale-fact regression, or OOD collapse that cannot be bounded by policy.
- Multi-agent: the deterministic gain disappears in the model-backed replication, or cost/latency grows by more than roughly 50%.
- Framework: no reduction in failure-handling code or recovery defects under the same persistence and fault-injection test.
- Temporal: no reproducible benefit for cross-process recovery or human waits.

