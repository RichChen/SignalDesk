# Real embedding memory gate

This run evaluates FastEmbed as a candidate generator for the curated B0
memory contract. It does not call a language model for synthesis. Only active
records enter the index; superseded and tombstoned records are excluded before
embedding search. Service metadata is filtered before ranking, and a fixed
cosine threshold of `0.45` produces abstention when no safe candidate exists.

## Fixture

- 1,000 active facts
- 100 conflict pairs; the newer fact remains active and the older fact is superseded
- 100 tombstoned facts
- 100 OOD queries
- 100 exact queries and 200 controlled paraphrases
- 600 total queries

## Results

FastEmbed: `BAAI/bge-small-en-v1.5`, 384 dimensions.

| Query group | Positive hit | Abstention | False positive |
|---|---:|---:|---:|
| Exact | 1.0000 | n/a | n/a |
| Paraphrase | 1.0000 | n/a | n/a |
| Conflict/version | 1.0000 current | 0.0000 | 0.0000 |
| Deleted | n/a | 1.0000 | 0.0000 |
| OOD | n/a | 1.0000 | 0.0000 |

The active index contained 1,100 records after conflict replacement. Index build
took about 20.4 seconds on this machine. Query p50/p95 latency was
`11.87/33.38 ms`. No superseded ID entered the accepted context.

## Interpretation

This is a retrieval and lifecycle gate, not evidence that a model produces
better incident reports with memory. FastEmbed recovered the controlled
paraphrases while service filtering and active-only indexing prevented deleted,
superseded, and OOD memory from entering context. The next consumption test
should compare no-memory versus memory-augmented synthesis on held-out facts,
with claim grounding and cost recorded. Until then, B0 remains the authority
and FastEmbed is an opt-in candidate generator.

## Reproduction

```powershell
experiments\rag\.venv-noisy-embed\Scripts\python.exe experiments\memory\real_embedding_memory.py
```

The raw per-query results are in `real_embedding_results.json`. The fixture is
synthetic and contains no personal or production data. No API key or raw model
response is persisted.
