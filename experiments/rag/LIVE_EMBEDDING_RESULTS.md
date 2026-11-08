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

## Successful direct-route retry

The machine's proxy environment points at a SOCKS endpoint, but the active `httpx` environment lacks `socksio`. A direct connection (`trust_env=False`) reached PyPI successfully, so the retry cleared proxy variables only for the isolated process and did not change system settings.

`fastembed==0.9.1` installed successfully. The first model load downloaded `BAAI/bge-small-en-v1.5` (384 dimensions; approximately 67.2 MB cached) and completed the fixed 30-document/60-query run:

| Backend | Recall@5 | MRR | Citation precision@5 | Root-cause hit@1 | p50 latency | p95 latency |
|---|---:|---:|---:|---:|---:|---:|
| BM25 | 0.6667 | 0.5833 | 0.1333 | 0.5000 | 0.2871 ms | 0.4627 ms |
| A0-RRF + fastembed | 1.0000 | 0.8167 | 0.2000 | 0.6333 | 112.7849 ms | 198.6233 ms |

This is a valid real-embedding result. It preserves Recall@5 and citation precision relative to the TF-IDF fallback, while adding roughly 113 ms p50 query latency on this machine. The fallback remains useful for tests and offline startup; production can choose the provider explicitly.

