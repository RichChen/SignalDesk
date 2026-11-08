# Hidden DeepSeek Flash ablation

This run evaluates the configured OpenAI-compatible provider on six held-out
synthetic incidents. The cases include noisy observations, superseded runbooks,
configuration version conflicts, regional routing, prompt-injection policy
signals, and an unseen service name. The fixture is separate from the normal
12-case ablation so its details do not leak into prompt or evaluator design.

## Contract

- Provider: `deepseek-flash` through the project `.env`
- Cases: 6 hidden synthetic incidents
- Modes: `single`, `parallel`, `parallel_verifier`
- Requests: 24 total (`6 single + 12 specialist + 6 verifier`)
- Failures: 0
- Proxy handling: the runner used `httpx.Client(trust_env=False)`; no system
  proxy or credential was changed
- Data handling: no personal or production data; the result file contains no
  API key

The provider response usage fields were not persisted by the current
`OpenAICompatibleProvider`, so this run cannot claim an exact bill. Using the
same conservative envelope as the first ablation (8K input tokens plus 1K
output tokens per request, cache miss), 24 requests are approximately `$0.043`
off-peak or `$0.086` at peak under the published `deepseek-flash` rates. The
next harness change should record only numeric `prompt_tokens`,
`completion_tokens`, and `total_tokens` fields from the provider response so a
real usage total can replace this estimate.

## Results

| Mode | Coverage of current runbook | Strict unsupported-citation rate* | Root-cause hit | p50 latency | Requests |
|---|---:|---:|---:|---:|---:|
| single | 1.0000 | 0.7722 | 1.0000 | 3,544 ms | 6 |
| parallel | 1.0000 | 0.6631 | 1.0000 | 6,467 ms | 12 |
| parallel + verifier | 1.0000 | 0.7806 | 1.0000 | 10,957 ms | 18 |

\* The provider emits citations for observation sources (`metrics`, `logs`,
`deploy`, and similar) as well as the runbook ID. This strict metric counts
everything except the one required current runbook ID as unsupported. It is a
conservative citation-format signal, not a claim-entailment score. All modes
included the current runbook in every case. The result shows that adding a
verifier call by itself did not remove noisy source labels on this harder
fixture; the product needs a typed evidence-citation gate rather than trusting
the model's free-form citation list.

The verifier still preserved root-cause hit and current-runbook coverage, while
adding roughly 3.1 seconds to the single-pass p50. Parallel specialists reduced
the strict unsupported rate from `0.7722` to `0.6631`, but doubled latency and
did not improve diagnosis hit rate. This is a reason to keep the specialist
shape behind a feature flag and invest in citation validation before spending
more calls.

## Failure and stale-reference checks

The run had no provider failures. A separate post-processing check found that
superseded `*-old` runbook IDs appeared in only a small minority of citations:

| Mode | Superseded-runbook citation share | Current-runbook present |
|---|---:|---:|
| single | 0.0333 | 6/6 |
| parallel | 0.0446 | 6/6 |
| parallel + verifier | 0.0333 | 6/6 |

The verifier did not materially lower this stale-reference share. The next
implementation should pass a version-filtered runbook set to the model and
reject any `superseded` citation before approval. That is a control-plane gate,
not a prompt-only request.

## Limits

- Six hidden cases are synthetic and each has one known current runbook. They
  do not represent production incident volume, organizational terminology, or
  multilingual evidence.
- Root-cause hit is a term match in the returned diagnosis, not an expert
  adjudication of causal reasoning.
- Strict unsupported-citation rate is dominated by observation source labels,
  so it is a formatting and grounding signal rather than a complete
  entailment metric.
- Parallel specialists are run sequentially in this script to keep the test
  deterministic and within the API budget; the latency therefore measures
  request-sum overhead rather than a production async scheduler.
- No model weights, prompts, tool schemas, permissions, or evaluator code are
  changed by the run. It is an evaluation gate, not an RSI or RL update.

## Reproduction

Load the ignored root `.env` without printing it, then run:

```powershell
$envLines = Get-Content -LiteralPath '.env'
foreach($line in $envLines){
  if($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$'){
    $key=$Matches[1]; $value=$Matches[2].Trim()
    if($value.StartsWith('"') -and $value.EndsWith('"')){ $value=$value.Substring(1,$value.Length-2) }
    Set-Item -Path ("Env:" + $key) -Value $value
  }
}
python experiments/model_ablation/hidden_ablation.py
```

The script itself creates an `httpx` client with `trust_env=False` for the
remote path. If the three `SIGNALDESK_LLM_*` variables are absent, it falls
back to the deterministic provider and remains offline.

## Decision

This run supports a narrow conclusion: DeepSeek Flash can identify the six
root-cause patterns and current runbooks reliably on the held-out synthetic
fixture, but free-form citations remain noisy and the verifier call is costly
without a typed evidence gate. Keep `parallel_verifier` as an experimental
path, add citation/version validation in the control plane, and do not claim
general multi-agent quality gains from this result alone.

