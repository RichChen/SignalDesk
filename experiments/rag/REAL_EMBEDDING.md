# Real embedding rerun

## Attempt

The fixed RAG corpus and query set were kept unchanged. A local isolated environment was created at `experiments/rag/.venv-real-embed`, and the following command was attempted:

```powershell
experiments\rag\.venv-real-embed\Scripts\python.exe -m pip install -q sentence-transformers
```

The install did not produce a completion result in the available execution window and was interrupted. No model was downloaded and no real-embedding metric is reported. The original deterministic experiment remains the valid baseline.

## Current evidence

The fallback A0-RRF result is:

| method | Recall@5 | MRR | citation precision@5 | root-cause hit@1 | p50 ms |
|---|---:|---:|---:|---:|---:|
| BM25 | 0.6667 | 0.5833 | 0.1333 | 0.5000 | 0.2838 |
| A0-RRF + TF-IDF fallback | 1.0000 | 0.8333 | 0.2000 | 0.6667 | 0.2288 |

The next rerun should use one pinned small embedding model and record its model revision, download size, CPU/GPU, wall-clock build time, and the same fixed metrics. Until that is done, the semantic gain is an experiment result, not evidence about a production embedding model.

