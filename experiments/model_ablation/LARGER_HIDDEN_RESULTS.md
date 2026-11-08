# Larger hidden DeepSeek Flash ablation

This run extends the noisy/version-conflict fixture to 20 held-out synthetic
incidents. It compares one full-evidence model call with two specialist calls.
The same specialist outputs are scored twice: as raw model citations and after
the deterministic typed/version gate. The gate adds no model calls.

## Contract

- Provider: project `.env` OpenAI-compatible endpoint (`deepseek-flash`)
- Cases: 20 held-out synthetic variants
- Actual provider requests: 60 (`20` single + `40` specialist calls)
- Modes: `single`, `parallel_raw`, `parallel_typed_gate`
- Failures: 0
- Data: synthetic incidents only; no personal or production data
- Network: `httpx.Client(trust_env=False)`; no system proxy or credential was changed

## Results

| Mode | Current-runbook coverage | Root-cause hit | Strict unsupported citation rate | Raw stale citation rate | Gate rejection rate | p50 / p95 latency |
|---|---:|---:|---:|---:|---:|---:|
| single | 1.0000 | 1.0000 | 0.7625 | 0.0100 | 0.0100 | 3,721 / 4,838 ms |
| parallel raw | 1.0000 | 1.0000 | 0.6816 | 0.0509 | 0.0509 | 6,339 / 8,318 ms |
| parallel + typed gate | 1.0000 | 1.0000 | 0.7692 | 0.0509* | 0.0509 | 6,339 / 8,318 ms |

\* The stale rate column reports raw model output for both parallel rows. After
the typed gate, every stale citation in this fixture was rejected; the accepted
parallel citation list had zero stale IDs. The strict unsupported metric counts
valid observation IDs as unsupported because its denominator treats the current
runbook as the only gold source. Claim-level source typing should be used for a
production metric.

## Usage and cost

The provider returned usage metadata for all 60 calls:

- prompt tokens: `27,274`
- completion tokens: `26,733`
- total tokens: `54,007`
- cache-hit input tokens reported: `0`
- cache-miss input tokens: `27,274`

At the published DeepSeek Flash cache-miss rates this is approximately
`$0.02013` off-peak or `$0.04026` at peak rates. This is a usage-based
calculation, not a provider billing statement. The result JSON stores only
normalized counters and metrics; it contains no API key.

## Decision

The larger held-out set preserves current-runbook coverage and root-cause hit,
but parallel specialists roughly double p50 latency and still emit noisy
citations. The deterministic gate removes stale IDs without model calls. Keep
specialists behind a feature flag and make the typed/version gate mandatory for
any citation that reaches an approval or memory-writing path. Do not claim that
parallel reasoning improves diagnosis quality from this fixture: all three arms
have the same root-cause hit.

The next meaningful evaluation should score claim-to-span support with
observation/runbook source types, include negation and partial-support claims,
and use a human spot-check. This run is still synthetic and does not establish
production incident quality or general multi-agent superiority.

## Reproduction

The script loads the ignored project `.env` without printing it and uses a
direct HTTP client that ignores inherited proxy variables:

```powershell
python experiments/model_ablation/larger_hidden_ablation.py
```

Raw per-case outputs and normalized usage are stored in
`larger_hidden_results.json`.
