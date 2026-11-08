# Local model provider probe

Probe time: 2026-11-08 (local workspace session)

No provider credentials or endpoint settings were present in the process environment. Only presence was checked; values were not printed.

| Setting | Present |
|---|---|
| `SIGNALDESK_LLM_BASE_URL` | no |
| `SIGNALDESK_LLM_API_KEY` | no |
| `SIGNALDESK_LLM_MODEL` | no |
| `OPENAI_API_KEY` | no |
| `ANTHROPIC_API_KEY` | no |
| `OLLAMA_HOST` | no |

The following loopback endpoints were probed with a one-second timeout and did not return a response:

- `http://127.0.0.1:11434/api/tags` (Ollama)
- `http://127.0.0.1:11434/v1/models` (Ollama OpenAI-compatible route)
- `http://127.0.0.1:8000/v1/models`
- `http://127.0.0.1:8080/v1/models`
- `http://127.0.0.1:1234/v1/models` (common local model UI port)

No real model-backed ablation was run. The existing deterministic provider results remain valid as a control-path test only. To run the same experiment with a real provider, supply a reachable OpenAI-compatible base URL, model name, and API key (or a local endpoint that accepts a placeholder key), then run:

```powershell
python experiments\model_ablation\run_experiment.py
```

