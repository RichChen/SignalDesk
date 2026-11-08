# Minimal RAG experiment

This experiment compares a transparent BM25 baseline with A0-RRF: a service metadata filter plus reciprocal rank fusion over BM25 and a replaceable semantic arm.

The default deliberately avoids model downloads and external APIs. The goal is to make the first retrieval decision measurable in minutes. Optional neural backends are explicit and preserve the same fixed corpus/query set.

Run from the repository root:

```powershell
python experiments/rag/run_experiment.py
# Optional, after installing the embeddings extra:
python experiments/rag/run_experiment.py --embedding sentence-transformers
python experiments/rag/run_experiment.py --embedding fastembed
```

Outputs:

- `data/documents.jsonl` — 30 synthetic operational documents.
- `data/queries.jsonl` — 60 queries with known service, scenario, version, and expected document.
- `results.json` — machine-readable metrics.
- `RESULTS.md` — human-readable comparison.

Metrics are Recall@5, MRR, citation precision@5, root-cause hit@1, and p50/p95 retrieval latency. The synthetic labels measure retrieval behavior only; they do not establish production incident diagnosis quality.

