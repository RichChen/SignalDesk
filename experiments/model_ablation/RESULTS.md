# Results

The current run used `deterministic-mock` because no remote provider was configured.

| Mode | Coverage | Unsupported claim rate | Root-cause hit | p50 latency |
|---|---:|---:|---:|---:|
| single | 1.0000 | 0.0000 | 0.2500 | ~0.004 ms |
| parallel | 1.0000 | 0.0000 | 0.2500 | ~0.004 ms |
| parallel + verifier | 1.0000 | 0.0000 | 0.2500 | ~0.004 ms |

These numbers are control-flow checks only. The deterministic provider emits the
same bounded synthesis behavior for each case, so they do not measure LLM
reasoning quality or prove that parallel model calls are better. Configure an
OpenAI-compatible endpoint and rerun the same fixed cases for a real model
comparison; the script records provider name and metrics without persisting the
API key.

