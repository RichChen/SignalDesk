# Offline contextual-bandit replay gate

This experiment uses the existing 500 deterministic observation-policy
trajectories. The first 250 traces train a small context/action UCB table using
only the reward of the action it selected. The remaining 250 traces are held
out for direct replay. A uniform-random logging policy supplies an
inverse-propensity estimate (IPS) with propensity `1/6`.

| Policy | Direct replay hit | Direct mean reward | IPS mean reward | IPS nonzero fraction |
|---|---:|---:|---:|---:|
| heuristic | 1.0000 | 0.9799 | 1.2705 | 0.2160 |
| contextual UCB | 0.8360 | 0.8150 | 1.0556 | 0.1960 |
| random | 0.2040 | 0.1830 | 0.1474 | 0.1640 |
| abstention fallback | 1.0000 | 0.9799 | 1.2705 | 0.2160 |

The UCB policy learns useful context/action associations from bandit feedback,
but it does not beat the hand-written heuristic on this fixture. The IPS
estimates have high variance because the uniform logging policy observes the
target action on only about one sixth of rows; they are an evaluator smoke
test, not a claim of policy value. The abstention arm does not abstain on this
closed-world fixture, so it provides no safety evidence yet.

No API calls, model training, or online exploration happened. The next gate
must use real or human-reviewed traces with candidate-action propensities,
abstention cases, and held-out incident families before comparing LinUCB,
Thompson sampling, or offline RL.

Reproduce with:

```powershell
python experiments/rl/offline_bandit.py
python -m pytest experiments/rl/test_offline_bandit.py
```

