# B0 safety-gate replay

This replay is a deterministic productization check for the opt-in memory safety
gate. It uses 100 exact-key cases: single facts, contemporaneous conflicts,
source-priority conflicts, low-confidence facts, tombstoned facts, and OOD keys.
No model, network call, or new dependency is used.

## Result

| Metric | Result |
|---|---:|
| Cases | 100 |
| Decision accuracy | 1.0 |
| Ambiguous conflicts selected by raw B0 latest-value query | 25 |
| Ambiguous conflicts selected by safety gate | 0 |
| Stale/tombstoned facts admitted by safety gate | 0 |

The replay validates that the product-facing gate preserves abstention and
source-priority behavior across repeated cases. It does not establish semantic
contradiction detection, calibrated confidence, or quality on real incident
language. Run it with `python safety_replay.py` from this directory.
