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

## Evidence provenance

The review response also returns `evidence_provenance`, a list that is exactly
as long as `evidence` and in the same order. Each entry is a normalized,
read-only view of one stored evidence record:

| Field | Meaning |
| --- | --- |
| `evidence_id` | Primary key of the evidence row. |
| `source` | Evidence source type as recorded (for example `metrics` or `logs`). |
| `claim` | Claim text truncated to 120 characters for display. |
| `recorded_at` | The stored `created_at` timestamp. |
| `connector` | `metadata.connector`, or `null` when no connector was recorded. |
| `access` | `metadata.access` (for example `read-only`), or `null`. |
| `provider` | `metadata.provider`, or `null`. |
| `query` | `metadata.query`, or `null`. |
| `hash` | The stored record hash. |
| `previous_hash` | The hash this record links back to. |
| `content_hash_valid` | Whether recomputing the content digest for this record reproduces `hash`. |
| `chain_link_valid` | Whether `previous_hash` matches the preceding record's `hash`; the first record compares against `GENESIS`. |
| `runbook_ref` | Any runbook metadata fields present (`runbook_id`, `runbook_title`, `runbook_version`, `runbook`), otherwise `null`. |

`content_hash_valid` is computed per record with the same payload and
`sha256(json.dumps(payload, sort_keys=True))` rule used by
`InvestigationEngine._evidence`, so one tampered row is flagged without
changing the verdict for its neighbors. Likewise, `chain_link_valid` is decided
record by record instead of collapsing the whole chain into a single boolean.

This section is strictly read-only: it does not write to the database, call a
model, or make network requests, and it never reorders or mutates `evidence`.
Malformed `metadata_json`, `null` metadata, and non-object metadata all degrade
to an empty mapping instead of raising.

When a record has no connector metadata, `connector` is `null` and the UI shows
`fixture` with a subdued style. This degradation is deliberate: demo fixture
evidence is presented as "source not recorded" rather than being assigned a
guessed provider.
