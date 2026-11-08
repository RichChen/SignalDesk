# Real DeepSeek Flash citation grounding evaluation

This run evaluates source-level evidence grounding on 12 synthetic incident cases. Each case contains two observations (`metrics`, `logs`) and three runbooks: one current runbook, one stale conflicting version, and one unrelated document. The expected current runbook id is recorded in the JSON fixture. No personal, resume, or production data was sent to the provider.

## Run contract

- Provider/model: OpenAI-compatible `deepseek-flash`
- Cases: 12
- Requests: 24 total (12 diagnosis generations + 12 verifier calls)
- Modes: `single` and `with_verifier`
- Temperature: 0
- Proxy handling: the Python client uses `trust_env=False`; no system proxy or `.env` value was changed.
- Reproduction: `python experiments/rag/run_real_citation_eval.py`

## Results

| Mode | Cases | Current-runbook recall | Strict runbook-only precision | Strict unsupported rate | Verifier accepted current runbook | p50 total latency |
|---|---:|---:|---:|---:|---:|---:|
| single | 12 | 1.0000 | 0.3333 | 0.6667 | n/a | 6,391.506 ms |
| with verifier | 12 | 1.0000 | 0.3333 | 0.6667 | 1.0000 | 10,892.818 ms |

The strict precision column intentionally counts only the current runbook as the gold source. The model also cited `metrics` and `logs`, which are valid incident observations but are not runbook ids; therefore the strict number is a diagnostic of citation typing rather than a claim that two-thirds of the model's evidence was false. On this easy fixture the verifier accepted all three source ids and did not improve strict precision. This is the main limitation: a second model call cannot establish entailment by itself, and the verifier result is not evidence of a general quality gain.

The broader source-level interpretation is that all 12 drafts cited the current runbook and did not cite the stale or unrelated runbook. A claim-level evaluator is still required to distinguish a supported metric/log statement from an overconfident diagnosis.

## Usage and cost

The provider returned usage metadata for every call. Across both generation and verifier calls:

- input/prompt tokens: 19,078
- cached input tokens: 9,216
- cache-miss input tokens: 9,862
- output/completion tokens: 32,690
- total tokens: 51,768

Using the official DeepSeek Flash off-peak rates recorded in the project research (`$0.003/M` cached input, `$0.15/M` cache-miss input, `$0.60/M` output), the observed usage is approximately **$0.0211**. The script's conservative cache-miss envelope is `$0.0225`; peak pricing would be higher. These are usage-based estimates, not a billing statement.

## Interpretation

The run shows that the current provider path can return structured claims and preserve current-version citations at low cost. It does not establish that an LLM verifier improves citation entailment. The next meaningful gate is a held-out set with intentionally unsupported claims, partial-support claims, and stale-version traps, scored by a deterministic claim-to-span checker plus human spot review. The verifier should only be promoted if it increases claim-level precision without hiding supported evidence and without exceeding the latency/cost budget.

## Files

- Raw per-call usage, drafts, verifier outputs, and latency: `real_citation_results.json`
- Reproducible harness: `run_real_citation_eval.py`

