# Model provider boundary

SignalDesk keeps model access behind a small provider contract. The default `DeterministicMockProvider` is offline and reproducible. `OpenAICompatibleProvider` can call a local Ollama/vLLM endpoint, a self-hosted gateway, or a hosted API only when the application is explicitly configured with a base URL, API key, and model.

The provider receives an incident summary, read-only observations, and retrieved runbooks. It must return structured JSON containing a diagnosis, confidence, and citation IDs. Raw prompts and provider responses should be treated as sensitive telemetry; production deployments need redaction, retention rules, and tenant-scoped credentials before sending data to a hosted service.

The investigator selects the deterministic provider by default. If all three `SIGNALDESK_LLM_BASE_URL`, `SIGNALDESK_LLM_API_KEY`, and `SIGNALDESK_LLM_MODEL` values are set, the application selects `OpenAICompatibleProvider` at startup, but still makes no request until an investigation reaches synthesis. This keeps tests and the offline demo independent of network access while making a real provider an explicit opt-in quality experiment.

When a provider response contains OpenAI-compatible usage counters, the adapter
keeps only normalized non-negative integers (`prompt_tokens`,
`completion_tokens`, `total_tokens`, and optional cache hit/miss counters) on
the in-memory synthesis result. It does not retain the raw response or expose
the API key. The model ablation harness aggregates these counters as
`usage_totals`; older runs without usage fields remain estimates and must not
be presented as provider billing records.
