# Live embedding retry

Date: 2026-11-08

## Attempt

The fixed RAG corpus and query set were kept unchanged: 30 documents and 60 queries. The first optional backend attempted was `fastembed` in an isolated `experiments/rag/.venv-live-embed` environment.

Command:

```powershell
python -m venv .venv-live-embed
.\.venv-live-embed\Scripts\python.exe -m pip install -q fastembed
```

The installation did not finish after approximately 150 seconds and was interrupted. The package was not importable afterwards, and no embedding model was downloaded. The isolated environment was removed after the attempt.

## Baseline retained

The last completed run remains the only valid metric result:

| Backend | Recall@5 | MRR | Citation precision@5 | Root-cause hit@1 | p50 latency |
|---|---:|---:|---:|---:|---:|
| BM25 | 0.6667 | 0.5833 | 0.1333 | 0.5000 | 0.25 ms |
| A0-RRF + TF-IDF fallback | 1.0000 | 0.8333 | 0.2000 | 0.6667 | 0.22 ms |

No real embedding metrics are reported. The next valid attempt should use a pre-cached model or a reachable local inference endpoint, record model/version/dimension/download size/load time/p50/p95, and rerun the same script without changing the labels.

