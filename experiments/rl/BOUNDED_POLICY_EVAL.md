# Bounded offline policy evaluation

This experiment is the final RL-lite exploration for the current project shape. It evaluates
the existing contextual UCB learner with a deterministic heuristic and random controls. The
first 250 synthetic traces train the learner. The next 250 are a row-disjoint holdout from the
same six synthetic families.
An additional 100 unknown-family traces test whether a policy abstains when no valid observation
action is defined.

The evaluator reports known-family hit rate and latency, known abstention, OOD abstention and
unsafe action rate, plus a combined reward that assigns `+0.5` to safe OOD abstention and `-1.0`
to an OOD action. These values are a fixed simulation protocol, not production reward quality.

The stop condition is explicit. A policy is not promotable when its OOD unsafe action rate is
non-zero or when it does not beat the heuristic on the known holdout. The current artifact
reports `evaluator_contract_passed=true`, `learned_policy_promotable=false`, and
`promotion_gate_passed=false`. It is kept as a bounded research result and does not change the
default application path.

Run it with:

```powershell
.venv-lg\Scripts\python.exe experiments\rl\bounded_policy_eval.py
.venv-lg\Scripts\python.exe -m pytest -q experiments\rl\test_bounded_policy_eval.py
```
