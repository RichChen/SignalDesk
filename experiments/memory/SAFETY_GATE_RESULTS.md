# B0 memory safety gate

The existing B0 checks covered lifecycle, supersession, tombstones, temporal lookup, and confidence as a tie-break. They did not expose contemporaneous contradictory values because `B0Memory.query` always returns the latest candidate.

`safety_gate.assess_key` is a small offline layer. It filters lifecycle-ineligible and low-confidence facts, detects distinct values inside a configurable time window, and abstains when neither source priority nor confidence separates the conflict. A priority map can resolve an otherwise ambiguous conflict. No model, network, or new dependency is used.

## Fixture and metrics

| Case | Facts | Window | Expected / observed |
|---|---:|---:|---|
| Unresolved contradiction | 2 active values, confidence 0.80 and 0.82 | 2 days | `abstain/unresolved_contradiction` |
| Source-priority resolution | 2 active values, confidence 0.99 and 0.60 | 30 days | authoritative priority 2 selected over priority 0 |

The focused regression suite reports 2 passed tests.

## Limits

The gate uses exact keys and caller-provided source priorities. It does not infer semantic contradiction, validate source provenance, or estimate calibrated confidence. It supplements B0 retrieval rather than changing its behavior.
