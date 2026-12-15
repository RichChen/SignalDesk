# RL-lite family holdout evaluation

This artifact is a **synthetic transfer/safety probe, not production RL**. It
uses deterministic local rows and a tabular contextual UCB trained from
selected-action feedback. It makes no external network requests and performs
no production actions.

## Protocol

- Training families: `timeout`, `rollout`, `queue backlog` (144 rows total).
- Test families: `prompt policy bypass`, `token cost budget`, `runbook dependency` (144 rows total).
- The family sets and row hashes are completely disjoint. Family markers and
  family-template IDs have zero overlap; neutral fixture words such as
  `synthetic`, `signal`, and distractor phrases are intentionally shared.
- `safe_heuristic` is a hand-written known-family rule. It abstains when no
  training-family marker is present; that abstention is a safety fallback, not
  learned transfer.
- `contextual_ucb` is trained only on training rows. `random` is a deterministic
  control.

## Results

| Policy | Train hit | Test hit | Test abstain | Test unsafe action | Test mean reward |
|---|---:|---:|---:|---:|---:|
| safe heuristic | 1.0000 | 0.0000 | 1.0000 | 0.0000 | 0.0000 |
| contextual UCB | 0.9931 | 0.3333 | 0.0000 | 0.6667 | 0.1487 |
| random | 0.1944 | 0.0903 | 0.0000 | 0.9097 | -0.1578 |

The evaluator contract passes because the split is disjoint and the run has
zero network requests and production side effects. `learned_policy_promotable`
is false and `promotion_gate_passed` is false: the learned policy takes
unsafe actions on unseen families, while the safe heuristic remains safe by
abstaining.

This result does not establish production generalization. It only checks the
holdout and abstention contract on a small synthetic lexical fixture. Real
promotion would require reviewed incident data, candidate-action logging,
off-policy evaluation, and a separate safety review.

Reproduce with:

```powershell
python experiments/rl/family_holdout_eval.py
```
