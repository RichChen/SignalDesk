# Hidden memory-consumption ablation

**Historical caveat:** the recorded FastEmbed query used held-out `root_terms`, so this
selection result is oracle-leaky. The script now removes that leakage; rerun it before
quoting updated retrieval numbers.

This fixture hides the root-cause detail from the incident summary, generic
runbook, and telemetry observations. Approved active memory contains the only
current explanation for eight incidents. Each case also has a superseded
contradictory lesson and a tombstoned lesson. Two unknown cases have no active
memory and should trigger abstention.

The experiment compares `no_memory`, `b0_approved_memory`, and
`fastembed_filtered_memory` across ten synthetic incidents. It uses DeepSeek
Flash only when the project `.env` is configured; the API key and raw responses
are never saved.

The raw output is in `hidden_memory_consumption_results.json`. The result is
intended to answer whether approved memory improves hidden diagnosis and
whether stale/deleted records leak into model context. It remains a synthetic
gate, not production-quality evidence.

## Results

| Mode | Known root hit | Memory citation | Stale/deleted use | Unknown abstention | p50 latency |
|---|---:|---:|---:|---:|---:|
| No memory | `0.0000` | `0.0000` | `0.0000` | `1.0000` | `3,235 ms` |
| B0 approved + contradictory records | `1.0000` | `0.8000` | `0.1000` | `0.5000` | `4,262 ms` |
| FastEmbed filtered active memory | `0.8750` | `0.8000` | `0.0000` | `0.5000` | `3,188 ms` |

The hidden fixture finally separates memory access from root-cause leakage:
the no-memory arm never found the hidden root terms, while the B0 arm found all
known roots. The B0 arm nevertheless cited one superseded/tombstoned record,
which is a concrete reason to keep the deterministic lifecycle gate mandatory.
The filtered FastEmbed arm had zero stale/deleted uses but missed one known
root pattern. Both memory arms cited the approved record in eight of ten cases.

The claim-grounding status remained conservative because the diagnosis often
combined observations and memory into a new sentence. This is evidence that
the current lexical evaluator needs the rule and human-review work already
planned; it is not evidence that the model's memory-backed claims were fully
entailed.

## Usage and cost

The run made 30 DeepSeek Flash requests with no failures. Observed totals were
`12,781` prompt tokens, `12,102` completion tokens, and `24,883` total tokens;
there were `512` cache-hit input tokens. The usage-based off-peak estimate is
approximately **$0.00910**; peak pricing is approximately **$0.01820**. These
are calculations from provider usage fields, not a billing statement.

## Decision

Keep B0 lifecycle and active-only FastEmbed filtering in the control plane.
Do not promote memory-augmented diagnosis yet: the B0 arm leaked one stale or
tombstoned citation, and the FastEmbed arm missed one hidden root pattern. The
next fixture should add more contradictory memories, confidence calibration,
and claim-level adjudication before any production memory write path changes.

