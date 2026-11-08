# B0 memory stress and OOD probe

Run from this directory:

```powershell
python ood_stress.py
python -m pytest -q test_ood_stress.py
```

The fixture contains 1,000 base facts, 100 superseding updates, 1,000 exact queries, 200 case-noise queries, 100 temporal queries, and 100 out-of-distribution keys.

| Measure | No memory | B0 |
|---|---:|---:|
| Exact factual hit | 0.0000 | 1.0000 |
| Case-noise hit | - | 1.0000 |
| Temporal consistency | - | 1.0000 |
| Stale current-value use | - | 0 |
| Deletion residual after repeated queries | - | 0 |
| OOD false positive | - | 0 |
| Exact-query p50 latency | 0.0003 ms | 1.5431 ms |
| Exact-query p95 latency | 0.0004 ms | 1.7998 ms |
| Peak traced allocation | - | 730,513 bytes |

The lifecycle and temporal semantics remain correct at this scale. The lookup cost is linear in the current reference implementation, so the next production step is an indexed store rather than more complex memory prompting.

This is still a deterministic key/value stress test. Case changes are the only noise transformation; it does not establish semantic paraphrase, long-horizon reasoning, OOD generalization, or LLM task improvement. Those require a model-backed benchmark with held-out incident language and manually verified answers.

