# B0 fact-memory experiment

This experiment is a small deterministic test of the proposed B0 long-term memory layer. It uses no model and no external service, so the result is a lifecycle and retrieval sanity check rather than a claim about semantic memory quality.

```powershell
cd D:\crq\src\new-project\experiments\memory
python run_experiment.py
pytest -q
```

The generator creates 30 incidents, 60 fact queries, 10 superseding updates, temporal probes, and a tombstone deletion check. The baseline intentionally has no cross-incident memory; the useful comparison is whether B0 preserves time and conflict semantics while keeping the lookup cheap.

