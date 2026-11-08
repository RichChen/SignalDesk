# Model-backed ablation

Run from the repository root:

```powershell
python experiments/model_ablation/run_experiment.py
```

The default is offline `DeterministicMockProvider`. To use a local, hosted,
or self-hosted OpenAI-compatible endpoint, set all three variables first:

```powershell
$env:SIGNALDESK_LLM_BASE_URL = "http://localhost:11434/v1"
$env:SIGNALDESK_LLM_API_KEY = "local"
$env:SIGNALDESK_LLM_MODEL = "your-model"
python experiments/model_ablation/run_experiment.py
```

The script does not print or persist the API key. It records the provider name,
metrics, latency, and whether a remote configuration was present. If the
endpoint returns usage metadata, it also records normalized token counters in
`usage_totals` and per-row `usage`; no raw provider response is persisted.
The existing `REAL_RESULTS.md` run predates this instrumentation, so its cost
figures are explicitly estimates rather than billing data.

