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

## Observed usage and cost envelope

The harness now persists only normalized usage counters, never the raw response
or API key. The rerun observed 36 requests and recorded:

- prompt tokens: `10,521`
- cache-hit input tokens: `4,608`
- cache-miss input tokens: `5,913`
- completion tokens: `11,737`
- total tokens: `22,258`

Using the published `deepseek-flash` rates (`$0.003/M` cache-hit input,
`$0.15/M` cache-miss input, `$0.60/M` output off-peak), this usage is about
`$0.00794` off-peak or `$0.01589` at peak rates. These are usage-based
calculations, not a billing statement. The earlier `$0.065-$0.13` figure was a
conservative 8K-input/1K-output cache-miss envelope and is retained only as
historical context; it should not be used for this observed run.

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

