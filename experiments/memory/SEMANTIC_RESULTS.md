# B0 semantic/OOD memory gate

This experiment separates lifecycle correctness from retrieval quality. It
loads 1,000 active facts, adds 100 conflicting updates and 100 tombstoned
facts, and evaluates 100 exact queries, 200 controlled paraphrases, 100
conflict queries, 100 deletion queries, and 100 OOD queries.

The comparison is B0 exact-key lookup versus a local character n-gram TF-IDF
index. The TF-IDF arm is a deterministic lexical proxy for semantic retrieval;
it is not a neural embedding result and no API request was made.

## Results

| Query group | B0 factual hit / abstention | Char-TFIDF factual hit / false positive | Interpretation |
|---|---:|---:|---|
| Exact (100) | hit `1.0000` | hit `1.0000` | Lifecycle store preserves exact lookup |
| Paraphrase (200) | hit `0.0000` | hit `1.0000` | B0 alone has no semantic retrieval; lexical proxy recovers this controlled language |
| Conflict/version (100) | current hit `1.0000` | current hit `1.0000` | Both arms return the active replacement and avoid superseded values |
| Deletion (100) | abstention `1.0000`, residual `0` | false positive `1.0000` | A free-form similarity index can resurrect a nearby active fact unless tombstone/source filters are applied after retrieval |
| OOD (100) | abstention `1.0000`, false positive `0` | false positive `1.0000` | Similarity alone does not provide safe OOD rejection; threshold and metadata gates are required |

The B0 exact-key p50 lookup latency was about `0.26–0.31 ms` in this fixture.
The batched TF-IDF arm was about `0.11–0.44 ms` per query in the recorded
categories. These local timings are implementation measurements, not a
throughput claim.

## Decision

Keep B0 lifecycle and deletion semantics as the authority. Add semantic
retrieval only as a candidate-generation layer, followed by service/version/
status filtering and a deterministic abstention threshold. The result does
not justify putting raw vector similarity directly into the active memory
path.

The next memory gate should use a real embedding model on the same fixture,
include human-checked paraphrases and partial matches, and measure whether
semantic retrieval improves grounded incident diagnosis without increasing
stale or deleted-memory use. A model-backed memory-consumption run should be
small and held out from the retrieval-index tuning.

## Reproduction

```powershell
python experiments/memory/semantic_ood.py
```

The raw metrics are in `semantic_results.json`. The fixture is synthetic and
contains no personal or production data.
