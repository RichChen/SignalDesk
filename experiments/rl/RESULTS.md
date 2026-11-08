# Offline observation-policy replay

This experiment validates the trajectory schema and replay calculation before
collecting real operator labels. It uses 500 deterministic synthetic traces
with six incident families and six read-only observation actions. The
heuristic policy matches a known keyword to the action that exposes the hidden
root-cause signal; the random policy is an inexpensive control.

| Policy | Hit rate | Mean reward | 95% reward interval | p50 latency |
|---|---:|---:|---:|---:|
| heuristic | 1.0000 | 0.9796 | [0.9790, 0.9802] | 20 ms |
| random | 0.1500 | 0.1291 | [0.0978, 0.1604] | 20 ms |

The result is a contract and replay smoke test. The heuristic wins because the
fixture was intentionally generated with the same keyword structure; it is not
evidence that keyword routing is a good production policy. The next useful
dataset must log candidate actions and outcomes from real or human-reviewed
incidents, then compare heuristic, LinUCB/Thompson, and abstention policies
with off-policy evaluation. No online exploration or model training happened
in this run, and no API calls were made.

Reproduce with:

```powershell
python experiments/rl/observation_policy.py
```

The JSON output contains `state_hash`, `state_json`, `candidate_actions`,
`chosen_action` (when a policy is replayed), `policy_version`, `reward`,
`done`, and outcome fields so it can be consumed by a later offline evaluator.

## Outcome closure replay

`experiments/rl/outcome_closure.py` replays 200 SQLite-backed decisions through
the approval closure path. Every record reached `done=true` with a terminal
outcome; repeated closure calls preserved the original reward and human
decision. The replay is a data-integrity check and does not train a policy.
