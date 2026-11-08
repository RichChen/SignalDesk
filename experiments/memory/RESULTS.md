# B0 memory experiment

Run `python run_experiment.py` to regenerate `results.json`.

The experiment is intentionally small and deterministic. It answers four engineering questions before adding an embedding model:

- Does the lifecycle prevent candidate facts from being retrieved?
- Does a later approved fact supersede an older fact only after its effective time?
- Does an explicit tombstone remove a fact from future reads?
- Is the in-memory lookup fast enough that a vector store is not needed for the first prototype?

The output reports factual hit rate, temporal consistency, conflict resolution, deletion residual, and p50 latency for the no-memory baseline and B0. It is a gate for implementation correctness, not evidence that B0 improves a language model.

