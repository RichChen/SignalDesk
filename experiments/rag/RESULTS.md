# RAG experiment results

Synthetic corpus: 30 documents (5 services × 6 incident scenarios), 60 queries (2 per document).
The semantic arm is a deterministic local TF-IDF cosine scorer so this experiment has no model download or API cost. Replace `Tfidf` with a real embedding provider in the next experiment.

| method | Recall@5 | MRR | citation precision@5 | root-cause hit@1 | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|---:|
| bm25 | 0.6667 | 0.5833 | 0.1333 | 0.5000 | 0.2514 | 0.3032 |
| a0_rrf | 1.0000 | 0.8333 | 0.2000 | 0.6667 | 0.2180 | 0.2585 |

## Interpretation

A0-RRF applies the service metadata filter and fuses BM25 and the local semantic arm with reciprocal rank fusion. This is a routing and evaluation baseline, not evidence that a production embedding model will improve diagnosis. The next gate is to replace the local arm with one real embedding model and rerun the same fixed queries.

## Reproduce

```powershell
python experiments/rag/run_experiment.py
```
