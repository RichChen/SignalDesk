# Real deepseek-flash ablation

This run used the project-root `.env` through a child process. The API key was never printed, persisted, or included in results.

## Run contract

- Provider: `openai-compatible`
- Cases: 12 synthetic incidents
- Modes: `single`, `parallel`, `parallel_verifier`
- Requests: 36 total
- No retries beyond the provider's normal request path
- Input data contains only synthetic fixtures

## Results

| Mode | Coverage | Unsupported citation rate | Root-cause hit | p50 latency |
|---|---:|---:|---:|---:|
| single | 1.0000 | 0.6111 | 1.0000 | 3706 ms |
| parallel | 1.0000 | 0.6667 | 1.0000 | 3212 ms |
| parallel + verifier | 1.0000 | 0.0000 | 1.0000 | 3365 ms |

The verifier removed unsupported citations on this fixed fixture. The sample is too small to claim a general multi-agent quality improvement, but it is the first real model result for the product's evidence gate.

## Cost estimate

The harness did not persist provider token usage, so this is an envelope rather than a billing record. At the published `deepseek-flash` rates, assuming 8K input tokens and 1K output tokens per request with cache miss, 36 requests are approximately `$0.065` off-peak or `$0.13` peak. Actual cost should be recomputed from provider usage fields before larger runs.

## Reproduction

Load the root `.env` without printing it, then run:

```powershell
$envLines = Get-Content -LiteralPath '.env'
foreach($line in $envLines){
  if($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$'){
    $key=$Matches[1]; $value=$Matches[2].Trim()
    if($value.StartsWith('"') -and $value.EndsWith('"')){ $value=$value.Substring(1,$value.Length-2) }
    Set-Item -Path ("Env:" + $key) -Value $value
  }
}
foreach($name in @('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')){
  Remove-Item -Path ("Env:" + $name) -ErrorAction SilentlyContinue
}
python experiments/model_ablation/run_experiment.py
```

