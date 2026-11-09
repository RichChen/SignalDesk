# Evidence review API

`EvidenceReviewService` is a deterministic, read-only projection over the existing
`evidence` table and `diagnosis` / `memory_review` timeline events. It does not
invoke a model or write to the database. `GET /api/incidents/{incident_id}/evidence/review`
accepts an optional `run_id` and returns the source evidence, the relevant audit
events, accepted citation and selected-memory IDs, rejected citation records,
an abstain flag, status, and stable reason strings.

The projection treats a missing gate or memory review as an abstention so an
incomplete audit trail cannot be presented as accepted evidence. Citation
rejection details remain unchanged from `app.citation_gate`, and unresolved
memory conflicts remain abstentions from `app.memory_safety`.
