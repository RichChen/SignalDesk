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
cd ..\model_ablation
python run_experiment.py
pytest -q
cd ..\durability
python durable_spike.py
pytest -q
cd ..\memory
python ood_stress.py
pytest -q test_ood_stress.py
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
| Model-backed harness | single vs parallel vs verifier on 12 cases with the currently configured provider | No remote provider was configured; deterministic-mock gave coverage `1.0`, unsupported `0`, root hit `0.25`, p50 `~0.004ms` | Keep the harness and rerun unchanged when a local or hosted provider is configured; this is not an LLM quality result |
| Real DeepSeek Flash harness | single vs parallel vs verifier on the same 12 synthetic cases, 36 requests, `deepseek-flash` | coverage `1.0` for all; unsupported claim `0.6111 -> 0.6667 -> 0`; root hit `1.0`; p50 `3706ms -> 3212ms -> 3365ms`; cost estimate about `$0.065-$0.13` | Keep verifier; real model result supports the control-flow shape on this small corpus, but rerun on hidden/noisy incidents before generalizing |
| Durability contract | stdlib append-only journal with 6 crash/duplicate cases | All cases recovered `COMPLETED`; 3 evidence records; side effect count `1`; duplicate-safe | Keep the idempotency/replay contract; defer Temporal until process-independent waits or workflow versioning are required |
| Temporal server | pinned `temporalio/temporal:1.4.1` + `temporalio==1.35.0`; retryable Activity, approval Signal, duplicate start/signal | Activity attempts `2`; workflow `COMPLETED`; duplicate start rejected; duplicate signal safe; evidence `metrics/logs/deploy` | Temporal is technically viable for cross-process waits/retries; still a focused smoke test, not load/operations proof |
| Memory stress/OOD | B0 on 1,000 facts, 100 updates, 1,000 exact, 200 case-noise, 100 temporal, 100 OOD queries | exact/noise/temporal hit `1.0`; stale use `0`; deletion residual `0`; OOD false positive `0`; p95 `1.80ms` | Keep B0 semantics; add semantic paraphrase and indexed storage before claiming memory quality |
| Bounded RSI | 28 traces: train/dev/hidden; proposal→replay→promotion with immutable model/tool/permission/evaluator gates | good proposal promoted; unsafe shortcut rolled back; tool-schema mutation rejected; 3 tests pass | Keep as a control-plane experiment only; real model traces and held-out incidents are required before policy promotion |
| Real embedding | live direct install of `fastembed==0.9.1`, `BAAI/bge-small-en-v1.5` (384d, ~67.2MB cache) on fixed 30-document/60-query corpus | A0-RRF+fastembed Recall@5 `1.0000`; MRR `0.8167`; citation precision `0.2`; root hit@1 `0.6333`; p50 `112.8ms`, p95 `198.6ms` | Real semantic arm works through direct access; keep TF-IDF as offline fallback and accept the latency tradeoff only when quality gates require it |
| Provider probe | local endpoints/env detection | no configured provider; localhost Ollama/OpenAI-compatible ports did not respond; no secrets printed | Keep deterministic default; rerun model-backed ablation when a local or hosted endpoint is configured |
| Temporal adapter | optional app adapter with lazy import and fallback | default in-process path remains offline; Temporal backend is selected only by config and records fallback reason | Keep the adapter boundary; use the pinned Temporal smoke path when cross-process waits/retries are needed |

## What is established

- A0-RRF improves retrieval metrics on the fixed synthetic corpus while adding negligible local latency.
- B0 lifecycle semantics are correct for approval, supersession, conflict resolution, and tombstone deletion.
- Both the explicit FSM and LangGraph can express the five-node workflow and human approval interrupt.
- On a deterministic control-flow fixture, parallel evidence specialists plus a typed verifier improve coverage and remove noisy claims.
- The provider and evaluation harness can run offline and preserve the same metrics when a real endpoint is configured later.
- The durability contract is implementable with an append-only journal and idempotency keys before introducing an external workflow service.
- A pinned Temporal server and SDK can execute retryable Activities, approval Signals, and duplicate-safe workflow boundaries in a focused smoke test.
- B0 remains correct under a larger deterministic stress fixture with supersession, temporal queries, and tombstone deletion.
- A bounded RSI control plane can promote safe configuration proposals and reject unsafe or schema-changing proposals on hidden replay gates.

## What is not established

- The RAG semantic arm now has a real fastembed result, but the measured latency is much higher than TF-IDF and the corpus is still synthetic.
- Synthetic retrieval labels do not prove incident diagnosis quality.
- B0 does not prove that a language model benefits from long-term memory.
- The LangGraph spike uses an in-memory checkpointer; it does not compare durable Postgres persistence, failure injection, or operational overhead.
- The multi-agent ablation is a deterministic control-flow test, not evidence that LLM multi-agent reasoning beats a single LLM.
- The successful fastembed run does not establish production throughput or quality on noisy real runbooks.
- The model-backed ablation has no remote model result because no provider was configured; its numbers are deterministic control-flow values.
- The durability spike is not a Temporal benchmark because no Temporal server was available locally.
- The B0 stress fixture uses exact keys and case noise, not semantic paraphrases or a language model.
- The provider probe found no local model endpoint or configured remote provider.
- The Temporal smoke test does not establish production operations, throughput, or migration safety.
- The bounded RSI result does not establish model self-improvement.
- No result justifies online RL or an unrestricted multi-agent swarm yet.

## Next seven-workday sequence

1. **Real embedding gate (0.5 day).** The fastembed path is now reproducible; rerun it on noisy/versioned real runbooks and decide whether the 100ms-scale p50 latency is justified by citation and root-cause gains.
2. **RAG evidence gate (0.5 day).** Add chunk IDs, version filters, and citation entailment checks. Stop if retrieval gains do not transfer to evidence-supported diagnosis.
3. **Memory semantic/OOD gate (1 day).** Add paraphrases, conflicting versions, stale facts, deletion probes, and unseen service names to the B0 dataset. Keep B0 only if conflict and deletion gates remain clean.
4. **Model-backed specialist ablation (1 day).** Replicate the deterministic single/parallel/verifier result with the same model, prompts, budget, and hidden incidents. Keep parallel specialists only if the coverage and verifier gains survive.
5. **Durability comparison (1–2 days).** Put the FSM and LangGraph behind the same Postgres checkpointer or workflow store, inject crashes at every node, and compare resume correctness, duplicate side effects, trace completeness, and debugging effort. Adopt LangGraph inside the workflow only if it wins this comparison.
6. **Evaluate the Temporal smoke test against real deployment needs (0.5–1 day).** The SDK/server path now works; only keep the dependency if cross-process waits, retries, or workflow versioning are required.
7. **Run the bounded RSI loop with real traces (1 day).** Keep model weights, tool schemas, permissions, evaluator code, and rollback fixed; promote only proposals that pass hidden quality, safety, cost, and deletion gates.
8. **Promote only measured provider results.** When a local or hosted provider is available, rerun `experiments/model_ablation` unchanged, save provider/model/latency/cost metadata, and compare against the deterministic control. Do not mix prompt changes with provider changes.

## Stop conditions

- Retrieval: no end-to-end citation/root-cause improvement after the real embedding gate.
- Memory: any deletion residual, stale-fact regression, or OOD collapse that cannot be bounded by policy.
- Multi-agent: the deterministic gain disappears in the model-backed replication, or cost/latency grows by more than roughly 50%.
- Framework: no reduction in failure-handling code or recovery defects under the same persistence and fault-injection test.
- Temporal: no reproducible benefit for cross-process recovery or human waits.
- RSI: any proposal that changes a forbidden surface, regresses hidden quality/safety, or lacks a rollback record.

