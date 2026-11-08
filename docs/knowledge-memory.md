# Knowledge and memory integration

The application now exposes two explicit seams:

- `GET /api/knowledge/search?q=...&service=...` uses A0-RRF. It combines lexical rank with a deterministic TF-IDF semantic fallback, applies service filtering, and returns citation metadata. A real embedding provider can be injected later without changing the API contract.
- `POST /api/memories` and `POST /api/memories/{id}/transition` implement the B0 lifecycle: `candidate -> verified -> approved -> active -> superseded/tombstone`.

The fallback is intentional. The fixed RAG experiment showed an A0-RRF gain on the synthetic set, but the real embedding installation did not finish in the available environment, so the application does not claim a neural embedding result yet. The memory API proves lifecycle, conflict and deletion semantics; it does not claim semantic or out-of-distribution memory quality.

