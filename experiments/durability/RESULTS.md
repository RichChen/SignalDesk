# Durability spike results

The local journal implementation passed the six-case matrix: normal completion, crash during triage, crash during evidence collection, crash while waiting for approval, duplicate webhook, and duplicate approval.

Acceptance conditions:

- recovery ends in `COMPLETED`;
- exactly three evidence records exist;
- the simulated `pause-rollout` side effect is recorded once;
- duplicate webhook and approval calls are safe;
- the journal contains enough events to replay the workflow.

This validates the idempotency and replay contract, not Temporal itself. A Temporal comparison remains worthwhile only when the project needs process-independent waits, retry policies, workflow versioning, and an operator-managed workflow service. The follow-up should pin a Temporal server version, run the same cases, record startup time and worker code, and compare operational complexity before adopting it.

