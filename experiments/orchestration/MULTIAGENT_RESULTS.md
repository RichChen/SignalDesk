# Multi-agent ablation

This is a deterministic control-flow experiment, not an LLM quality benchmark. It uses 12 fixed incidents: four failure shapes (dependency timeout, rollout regression, queue backlog, prompt injection) with three variants each. Every incident has three required evidence citations and one injected noisy observation.

## Configurations

- `single`: one investigator with a three-observation budget and no verifier.
- `parallel`: metrics/logs/deploy-style specialists return typed evidence bundles; the synthesizer trusts the bundle.
- `parallel_verifier`: the same specialist fan-out plus a verifier that drops unsupported/noisy claims before synthesis.

## Results

Run:

```powershell
python experiments\orchestration\multiagent_ablation.py
python -m pytest -q experiments\orchestration\test_multiagent_ablation.py
```

The script writes `multiagent_results.json`. The expected aggregate result on the fixed fixture is:

| Mode | Evidence coverage | Unsupported claim rate | Root-cause hit | Latency units | Events | Failure propagation |
|---|---:|---:|---:|---:|---:|---:|
| single | 0.6667 | 0.3333 | 0.0000 | 9 | 4 | 1.0000 |
| parallel | 1.0000 | 0.2500 | 0.0000 | 4 | 7 | 1.0000 |
| parallel + verifier | 1.0000 | 0.0000 | 1.0000 | 5 | 10 | 0.0000 |

The fixture supports a narrow conclusion: parallel collection improves coverage and latency, while a typed verifier is needed to prevent noisy evidence from propagating. It does not establish that an LLM multi-agent system is better than a single LLM; that requires a model-backed experiment with the same prompts, budget, and hidden incidents.

## Decision gate

Keep the parallel specialist shape only if a model-backed replication preserves the coverage gain and the verifier lowers unsupported claims without exceeding the latency/token budget. If the verifier does not improve evidence precision, keep a single investigator with typed tools.

