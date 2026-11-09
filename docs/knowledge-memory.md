# Knowledge and memory integration

The application now exposes two explicit seams:

- `GET /api/knowledge/search?q=...&service=...` uses A0-RRF. It combines lexical rank with a deterministic TF-IDF semantic fallback, applies service filtering, and returns citation metadata. A real embedding provider can be injected later without changing the API contract.
- `POST /api/memories` and `POST /api/memories/{id}/transition` implement the B0 lifecycle: `candidate -> verified -> approved -> active -> superseded/tombstone`.

The fallback is intentional. The fixed RAG experiment showed an A0-RRF gain on the synthetic set; a live `fastembed` run is available as an opt-in comparison, but its latency and citation results do not justify replacing the transparent default. The memory API proves lifecycle, conflict and deletion semantics; it does not claim semantic or out-of-distribution memory quality.

## Deterministic citation and version gate

Model output can propose source IDs, but it cannot make a source current or
prove that a sentence is entailed. `app.citation_gate` builds a typed catalog
for the current investigation: telemetry names are `observation` sources,
retrieved runbooks are `runbook` sources, and future policy or memory sources
can carry their own type, version, and lifecycle status. Unknown IDs and
`superseded`, `tombstone`, or revoked sources are rejected before the diagnosis
event exposes its accepted citations. The event retains rejection reasons for
review. This is a source/version integrity check; claim-to-span entailment
still needs a separate deterministic evaluator and human spot review.

`experiments/rag/claim_span_eval.py` now supplies that evaluator for a
controlled set of supported, partial, unsupported, stale, and unknown claims.
It remains an experimental tool until paraphrase, negation, cross-source
claims, and human-reviewed runbooks are covered. The memory semantic gate also
shows that character TF-IDF can recover controlled paraphrases but can resurrect
deleted or OOD facts without lifecycle and abstention filters; B0 remains the
authoritative memory layer.

## Product-facing memory review

The opt-in `POST /api/memories/assess` endpoint exposes the deterministic
contradiction gate without changing the default lifecycle. It maps persisted
memory rows to a service key, filters lifecycle-ineligible and low-confidence
records, and returns `selected` or `abstain` with a reason and conflicting
records. The Dashboard renders these review states alongside knowledge citation
states so an operator can see why a memory or source was accepted, rejected, or
held for review.

Every investigation now records a `memory_review` timeline event before
synthesis. The event carries the decision, reason, selected memory ID, and
conflict count. The review is intentionally audit-only until semantic memory
quality is strong enough to justify putting memory directly into the model
context.

The 100-case replay in
`experiments/memory/SAFETY_REPLAY_RESULTS.md` shows the gate selecting zero of
25 ambiguous conflicts and admitting zero tombstoned facts. This is a product
contract check for exact keys; it is not semantic contradiction detection or
confidence calibration.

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

