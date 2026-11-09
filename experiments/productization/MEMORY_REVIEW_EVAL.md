# DeepSeek Flash productization check

This bounded run checks the product contract around runbook citations, memory review, abstention, and evidence review. It uses four synthetic incidents and three arms per incident. The provider received no personal or production data.

## Run contract

- Provider/model: `deepseek-flash` through the configured OpenAI-compatible endpoint
- Requests: 12 total, one per incident and arm
- Arms: `no_memory`, `approved_memory`, `abstain_memory`
- Temperature: 0
- Output contract: diagnosis, confidence, citations, `memory_review`, and `evidence_review`
- Persistence: only numeric usage, latency, cost estimates, citations, statuses, and truncated diagnosis summaries are written. The API key, prompts, and raw provider responses are not written.
- Reproduction: `python experiments/productization/run_memory_review_eval.py`

## Results

| Arm | Root hit (all 4) | Runbook recall | Memory citation | Stale/deleted use | Evidence review | p50 latency | Off-peak estimate |
|---|---:|---:|---:|---:|---|---:|---:|
| no memory | 0.2500 | 1.0000 | 0.0000 | 0.0000 | 4 abstain | 3,601 ms | $0.00126917 |
| approved memory | 0.7500 | 1.0000 | 0.7500 | 0.0000 | 4 accepted | 5,639 ms | $0.00209567 |
| abstain memory | 0.2500 | 1.0000 | 0.0000 | 0.0000 | 4 abstain | 3,759 ms | $0.00146462 |

The unknown incident has no gold root cause, so the known-case root hit is 1/3 for no-memory and 3/3 for both memory arms. The abstain arm's root terms come from the incident fixture and observations, while its conflicted memory was not selected or cited. Runbook citation recall was 4/4 in every arm. No unsupported citation survived the deterministic post-review projection.

Usage totals across all 12 requests were 4,202 prompt tokens and 7,375
completion tokens, including 1,536 reported cache-hit tokens. The off-peak
estimate uses the project's existing DeepSeek rates of $0.003/M cached input,
$0.15/M uncached input, and $0.60/M output. It is an estimate, not a billing
statement; this rerun cost about $0.00483.

## Decision

Continue with a productization pass behind a feature flag. The approved-memory
arm remains promising on this hidden-root fixture, but the abstain arm varied
across reruns and still receives incident observations. Keep the deterministic
memory review and evidence review contract mandatory. Do not promote this as a
general quality claim because the sample is four synthetic incidents and the
model's structured fields are projected through a deterministic safety layer
rather than trusted directly.

## Files

- Harness: `run_memory_review_eval.py`
- Numeric and summary output: `memory_review_eval_results.json`
