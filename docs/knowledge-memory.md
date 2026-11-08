# Knowledge and memory integration

The application now exposes two explicit seams:

- `GET /api/knowledge/search?q=...&service=...` uses A0-RRF. It combines lexical rank with a deterministic TF-IDF semantic fallback, applies service filtering, and returns citation metadata. A real embedding provider can be injected later without changing the API contract.
- `POST /api/memories` and `POST /api/memories/{id}/transition` implement the B0 lifecycle: `candidate -> verified -> approved -> active -> superseded/tombstone`.

The fallback is intentional. The fixed RAG experiment showed an A0-RRF gain on the synthetic set, but the real embedding installation did not finish in the available environment, so the application does not claim a neural embedding result yet. The memory API proves lifecycle, conflict and deletion semantics; it does not claim semantic or out-of-distribution memory quality.

## Optional local embeddings

The application exposes a small `EmbeddingProvider` interface. The default `_TfidfFallback` is dependency-free and reports `fallback: true` in every search result. Local neural providers are opt-in:

```powershell
pip install -e ".[embeddings]"
```

```python
from app.retrieval import A0RRFKnowledgeRetriever, SentenceTransformerProvider

retriever = A0RRFKnowledgeRetriever(db, embedding_provider=SentenceTransformerProvider())
```

`FastEmbedProvider` is available for a lighter ONNX-backed path. Constructing either provider may download a model, so the application never creates one implicitly. Every result records the provider name, model, dimension, and whether the fallback was used. The fixed experiment can be rerun with an optional backend using `python experiments/rag/run_experiment.py --embedding sentence-transformers` or `--embedding fastembed`; missing optional dependencies produce an explicit error rather than fabricated metrics.

