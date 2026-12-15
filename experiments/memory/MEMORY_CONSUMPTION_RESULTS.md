# DeepSeek memory-consumption ablation

**Historical caveat:** the FastEmbed query used held-out `root_terms`, so the recorded
selection results are oracle-leaky and cannot support a retrieval-quality claim. The
script now removes that leakage; rerun it before quoting updated FastEmbed numbers.

This run compares three contexts on eight held-out synthetic incidents:
`no_memory`, `b0_approved_memory`, and `fastembed_filtered_memory`. The root
cause detail is present in approved memory records and absent from the generic
runbook. FastEmbed is used only to choose an active memory candidate; it is not
allowed to index superseded or tombstoned records.

## Results

| Mode | Root-cause hit | Memory citation rate | Unsupported citation rate | Stale/deleted memory use | p50 latency |
|---|---:|---:|---:|---:|---:|
| No memory | 1.0000 | 0.0000 | 0.6667 | 0.0000 | 2,358 ms |
| B0 approved memory | 1.0000 | 1.0000 | 0.5000 | 0.0000 | 3,512 ms |
| FastEmbed filtered memory | 1.0000 | 1.0000 | 0.5208 | 0.0000 | 2,559 ms |

The model found the root-cause terms even without memory on this fixture, so
the run does not show a diagnosis-quality gain from long-term memory. Memory
contexts were cited in every memory arm and no stale/deleted IDs entered the
accepted context. Unsupported citations remained common, which keeps the
deterministic source and claim gates necessary.

## Usage and cost

The run made 24 DeepSeek Flash requests (8 cases × 3 modes) with no failures.
Observed totals were 8,945 prompt tokens, 8,994 completion tokens, and 17,939
total tokens. There were no reported cache hits in this run. At the published
cache-miss/off-peak rates, the usage is approximately **$0.00674**; the peak
rate envelope is approximately **$0.01348**. These are usage calculations, not
a billing statement. Only normalized counters and synthetic outputs are saved;
the API key is never persisted.

## Decision

Keep B0 lifecycle and FastEmbed active-only filtering as the memory control
plane. Do not claim that memory improves incident diagnosis until a harder
fixture hides the root cause from the incident summary and generic runbook,
adds contradictory memory, and scores claim-level support with a held-out
evaluator. The next consumption experiment should also include human-checked
paraphrases and a no-memory abstention case.

## Reproduction

The embedding environment is local to the project and already contains the
cached BGE-small model:

```powershell
experiments\rag\.venv-noisy-embed\Scripts\python.exe experiments\memory\memory_consumption_ablation.py
```

The raw per-call results and normalized usage are in
`memory_consumption_results.json`. The fixture contains no personal or
production data.
