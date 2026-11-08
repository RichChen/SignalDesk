# Observation decision outcome closure

This replay exercises the full RL data contract from a telemetry decision to a
terminal human approval outcome. It uses 200 deterministic SQLite-backed
trajectories and calls the same `ObservationDecisionLogger.close_for_run` used
by the application approval endpoints.

Results are stored in `OUTCOME_CLOSURE_RESULTS.json`. Every trajectory reaches
`done=true` with a terminal outcome, and repeating the closure call does not
overwrite the original reward or human decision. This validates data integrity;
it does not train a policy or estimate production reward quality.

Reproduce with:

```powershell
python experiments/rl/outcome_closure.py
```
