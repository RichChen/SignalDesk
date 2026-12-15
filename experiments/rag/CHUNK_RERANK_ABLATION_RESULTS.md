# Chunk + Rerank ablation results

Corpus: 11 long Markdown runbooks, 12 tickets, 162 chunks after structural slice.

| method | Recall@5 | MRR | p50 ms | p95 ms |
|---|---:|---:|---:|---:|
| lexical | 1.0000 | 1.0000 | 0.8702 | 2.0537 |
| a0_rrf | 1.0000 | 1.0000 | 3.5288 | 6.8920 |
| chunk_rrf | 0.9167 | 0.9167 | 4.7632 | 11.0309 |
| chunk_rrf_rerank | 1.0000 | 1.0000 | 6.3771 | 15.8853 |

## Latency–quality trade-off

- `lexical` is cheapest and is the control baseline.
- `a0_rrf` is the G-01-shaped whole-document hybrid (TF-IDF fallback, offline).
- `chunk_rrf` alone can **lose** Recall@5 versus whole-document arms on this adversarial shared-vocabulary corpus (slices without a second stage).
- `chunk_rrf_rerank` recovers Recall/MRR but pays roughly an order of magnitude more p50/p95 than `lexical`; it does **not** beat `a0_rrf` on quality here.
- Therefore this arm stays opt-in experimental evidence, not a G-01 replacement.

## Reproduce

```powershell
python experiments/rag/chunk_rerank_ablation.py
```

- Default G-01 path remains whole-document A0-RRF without chunking or rerank.
- chunk_rrf_rerank uses Markdown slices + RRF + LexicalOverlapReranker (offline).
- Cross-encoder/API rerankers are opt-in via CrossEncoderReranker and are not required here.
