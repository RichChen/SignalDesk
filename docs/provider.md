# Model provider boundary

SignalDesk keeps model access behind a small provider contract. The default `DeterministicMockProvider` is offline and reproducible. `OpenAICompatibleProvider` can call a local Ollama/vLLM endpoint, a self-hosted gateway, or a hosted API only when the application is explicitly configured with a base URL, API key, and model.

The provider receives an incident summary, read-only observations, and retrieved runbooks. It must return structured JSON containing a diagnosis, confidence, and citation IDs. Raw prompts and provider responses should be treated as sensitive telemetry; production deployments need redaction, retention rules, and tenant-scoped credentials before sending data to a hosted service.

The current investigator still defaults to the deterministic provider. This keeps tests and the offline demo independent of network access. A real provider is an opt-in quality experiment, not a required dependency for running SignalDesk.

