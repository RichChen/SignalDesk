# RL and evaluation roadmap

SignalDesk should not begin by training an end-to-end policy that can change production. The safe boundary is to learn which read-only observation to request next, how to rank evidence, and when to abstain. Any mutation remains behind hard policy checks and human approval.

The first data-contract slice now exists: `policy_decisions` stores a hashed
state, candidate read-only actions, the chosen action, observation IDs, policy
version, latency/token cost, reward, completion flag, and outcome. The 500-trace
replay in `experiments/rl/RESULTS.md` is only a schema and evaluator smoke test;
its synthetic heuristic advantage is not evidence for a production policy.
An additional held-out contextual-UCB replay in
`experiments/rl/OFFLINE_BANDIT_RESULTS.md` exercises direct replay and IPS. It
does not beat the hand-written heuristic on the closed-world fixture, and its
uniform logging policy produces high-variance IPS estimates.
The application keeps the decision open while an investigation waits for
approval and closes it with terminal reward/outcome metadata after approval or
rejection. A 200-trajectory SQLite replay in
`experiments/rl/OUTCOME_CLOSURE_RESULTS.md` checks that closure is idempotent.

## 1. Contextual bandit for observation selection

At each investigation step, the state contains the incident summary, service and dependency identifiers, evidence already covered, remaining time/cost budget, current confidence, and candidate connector metadata. The action is one read-only observation: metrics window, log query, deploy diff, health check, runbook search, or `ask_human`/`stop`.

The first reward can be measured without a learned root-cause model:

```text
reward = new_grounded_evidence
       + confidence_gain
       - latency_cost
       - token_cost
       - irrelevant_call
       - duplicate_call
```

Start with the heuristic policy as the baseline and log every candidate action, not just the chosen one. A LinUCB or Thompson policy can then be evaluated offline with inverse propensity scoring or a doubly robust estimator. Exploration is limited to read-only connectors.

### What terminal reward actually means now

The step reward above is aspirational; what exists is a **terminal** reward written when the
incident reaches a decision. It is derived from the human decision and the action's fate, with the
derivation stored beside the number (`docs/action-execution.md`):

| decision | execution | reward | basis |
|---|---|---:|---|
| rejected | — | 0.0 | `rejected` |
| approved | executed | 1.0 | `executed` |
| approved | rolled_back | 0.1 | `rolled_back` |
| approved | failed | 0.05 | `execution_failed` |
| approved | not_requested | 0.6 | `approval_only` |
| approved | deferred | 0.0 | `pending_execution` |

Two of these are **placeholders that say so**. `approval_only` means execution was disabled, so
there is evidence a human approved and none about whether the action worked. `pending_execution`
means a second approver never arrived. Training on either without filtering teaches the policy to
predict the placeholder, which is worse than having no reward at all.

Also note what the reward does **not** contain: it is not grounded in whether the incident actually
recovered. There is no post-incident outcome field, no time-to-resolution, and no operator tendency
score. A policy fitted on this reward learns "did a human click approve", which is a proxy for
plausibility, not for correctness.

Terminal records are immutable through `close_for_run`; a change of fact (a rollback) goes through
`revise_for_run`, which records why and how many times. A decision that needs frequent revision is
itself a signal that the reward definition is wrong.

## 2. Preference optimization for reports

Collect paired operator choices between two diagnosis cards. The comparison should score evidence entailment, citation coverage, uncertainty calibration, action safety, and concision. DPO or a reward model is a better fit than PPO for this stage because the data is naturally pairwise and the report is not the real-time control policy.

## 3. Conservative offline RL for investigation strategy

Only after enough complete traces and postmortems exist should the system learn a longer-horizon policy. A trajectory contains the evidence graph, tool observations, candidate actions, policy version, latency, token cost, human decisions, and the eventual root cause. CQL or IQL can learn from these logged trajectories while staying conservative outside the data distribution.

The terminal reward should combine top-k root-cause correctness, evidence precision/recall, citation entailment, time to confidence, cost, false escalation, and abstention quality. Unsafe action or policy bypass is a hard negative, not a soft tradeoff.

## 4. GRPO in a simulator

GRPO becomes useful once a hidden-grader environment exists. Build a fault-injection simulator with service dependency graphs and agent trace failures: dependency timeout, rollout regression, queue backlog, prompt injection, tool permission drift, test leakage, and cost spike. Sample several structured JSON trajectories per incident and grade them on root cause, evidence links, budget, and safety. Hold out fault generators and topologies to catch scripted reward hacking.

This reuses the strongest lessons from the existing code-GRPO project: strict rollout/rendering consistency, raw trajectory capture, hidden tests, and paired evaluation. The environment changes from code repair to incident and agent-trace investigation.

## Data contract to add before training

The first version of this contract is now implemented in
`app/decision_log.py` and the `policy_decisions` SQLite table. The investigation
records the state hash and JSON, candidate read-only actions, chosen action,
policy/version, latency, token cost, provisional reward, terminal flag,
observation IDs, and outcome. Approval endpoints close the record with a
terminal human decision and reward. The offline replay fixture is in
`experiments/rl/observation_policy.py`; its synthetic heuristic win is a schema
smoke test, not a production policy result.

Each decision should eventually persist:

| Field | Purpose |
|---|---|
| `state_hash`, `state_json` | Reconstruct the exact decision context |
| `candidate_actions_json` | Enable offline policy evaluation |
| `chosen_action`, `observation_ids` | Link policy choice to evidence |
| `policy_name`, `policy_version` | Compare heuristic, bandit, and learned policies |
| `latency_ms`, `token_cost` | Measure operational efficiency |
| `reward`, `done` | Build replayable trajectories |
| `operator_rating`, `root_cause`, `recovery_ms` | Close the loop after the incident |

Recommended success metrics are root-cause top-1/top-3, evidence precision/recall, citation coverage, calibration/ECE, time-to-confidence, tool calls, token/latency cost, false-action rate, unsafe-action rate, abstention quality, approval acceptance, and recovery time. Every policy should be compared with the deterministic baseline using paired bootstrap confidence intervals.

