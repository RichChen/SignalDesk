# Investigation replay artifacts

`GET /api/runs/{run_id}/replay` returns a read-only `replay.v1` snapshot for one run. It
contains the incident input as captured in the run creation transaction, the current run row,
its timeline, evidence, actions and policy decisions. Each export reads these rows from one
database snapshot. Approval, execution and rollback recorded against this run can produce
a new revision. A subsequent investigation of the same incident leaves this run's export
stable. An action without an owning run stays in the incident view.

`evidence_chain` checks the incident chain from genesis through the last evidence ID owned
by this run. A run with no evidence returns zero checked rows and the genesis head. The
incident-wide integrity endpoint continues to check later evidence. The artifact digest
covers the exported payload so a saved revision can be checked for edits.

`incident_context_source=run_creation` identifies the full captured input, including the
incident status at launch. Read `run.status` for investigation progress. For runs created
before snapshots existed, `legacy_decision` includes the incident ID and any service, severity
and summary in the first recorded observation decision. `legacy_id_only` identifies runs
with no recorded decision. Historical fields missing from those records are omitted.

The endpoint makes no model or connector calls. Before returning, it checks that every row
belongs to the requested run or incident and that each policy decision's state hash still
matches its stored state. A broken artifact is rejected with HTTP 500 instead of being handed
to an offline evaluator.

The artifact is an input contract for offline policy evaluation and failure replay. It does
not re-execute an investigation, cancel an already-running worker, or establish that a
diagnosis is causally supported by the cited evidence. Those remain separate evaluation
boundaries.

## Fixed recovery matrix

`experiments/replay/failure_matrix.py` runs the dependency-free FSM through the normal path
and injects a crash after each durable checkpoint: `triage`, `evidence`, `verify`,
`synthesize`, and `approval`. Each row reloads the checkpoint and must finish with status
`COMPLETED`, exactly one simulated side effect, and a complete trace.

Run it with:

```powershell
.venv-lg\Scripts\python.exe experiments/replay/failure_matrix.py
```

The matrix is a recovery contract for the control plane. It does not measure diagnosis
quality or justify turning on a learning policy.
