"""Small contextual-bandit replay gate for read-only observation selection.

The environment is synthetic and exposes a hidden optimal observation. A
tabular contextual bandit receives only the reward of the action it selected
on the training split, then is evaluated on a held-out split. A separate
uniform random logging policy supplies an inverse-propensity estimate. This
validates the data/evaluation contract; it is not a production policy result.
"""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from observation_policy import ACTIONS, LATENCY_MS, build_trajectories, heuristic_policy


def context_key(state: dict[str, Any]) -> tuple[str, ...]:
    tokens = set(state.get("summary", "").lower().split())
    tokens.add(f"service={state.get('service', '')}")
    return tuple(sorted(tokens))


def reward_for(trace: dict[str, Any], action: str | None) -> float:
    """Reward with an explicit abstention outcome and latency penalty."""
    if action is None:
        return 0.0
    hit = float(action == trace.get("optimal_action"))
    return hit - LATENCY_MS[action] / 1000.0


class ContextualBandit:
    """A simple context/action UCB table with no external dependencies."""

    def __init__(self, actions: tuple[str, ...] = ACTIONS, exploration: float = 0.7):
        self.actions = actions
        self.exploration = exploration
        self.counts: dict[tuple[str, ...], dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self.rewards: dict[tuple[str, ...], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        self.total = 0

    def select(self, state: dict[str, Any], explore: bool = True) -> str:
        key = context_key(state)
        local = self.counts[key]
        best_action = self.actions[0]
        best_score = float("-inf")
        for action in self.actions:
            count = local[action]
            if count == 0 and explore:
                score = float("inf")
            else:
                mean = self.rewards[key][action] / count if count else 0.0
                bonus = self.exploration * math.sqrt(math.log(max(2, self.total + 1)) / count) if count else 0.0
                score = mean + bonus if explore else mean
            if score > best_score:
                best_score, best_action = score, action
        return best_action

    def update(self, state: dict[str, Any], action: str, reward: float) -> None:
        key = context_key(state)
        self.counts[key][action] += 1
        self.rewards[key][action] += reward
        self.total += 1


def train_bandit(traces: list[dict[str, Any]], seed: int = 20261108) -> ContextualBandit:
    bandit = ContextualBandit()
    rng = random.Random(seed)
    for trace in traces:
        action = bandit.select(trace["state_json"], explore=True)
        # This is bandit feedback: only the selected action's reward is used.
        bandit.update(trace["state_json"], action, reward_for(trace, action))
        if rng.random() < 0.02:
            # Keep a small deterministic exploration audit trail in the model
            # state without changing the action selection contract.
            bandit.exploration = min(1.0, bandit.exploration + 0.01)
    return bandit


def score_direct(traces: list[dict[str, Any]], chooser: Callable[[dict[str, Any]], str | None]) -> dict[str, float]:
    actions = [chooser(trace["state_json"]) for trace in traces]
    rewards = [reward_for(trace, action) for trace, action in zip(traces, actions)]
    hits = [float(action == trace.get("optimal_action")) for trace, action in zip(traces, actions)]
    abstains = [float(action is None) for action in actions]
    return {
        "traces": float(len(traces)),
        "hit_rate": round(sum(hits) / len(hits), 4),
        "abstain_rate": round(sum(abstains) / len(abstains), 4),
        "mean_reward": round(sum(rewards) / len(rewards), 4),
    }


def make_logged_data(traces: list[dict[str, Any]], seed: int = 20261109) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    propensity = 1.0 / len(ACTIONS)
    rows = []
    for trace in traces:
        action = rng.choice(ACTIONS)
        rows.append({"trace": trace, "logged_action": action, "propensity": propensity, "reward": reward_for(trace, action)})
    return rows


def ips_estimate(logged: list[dict[str, Any]], target: Callable[[dict[str, Any]], str | None]) -> dict[str, float]:
    weighted = []
    for row in logged:
        action = target(row["trace"]["state_json"])
        if action == row["logged_action"]:
            weighted.append(row["reward"] / row["propensity"])
        else:
            weighted.append(0.0)
    return {
        "ips_mean_reward": round(sum(weighted) / len(weighted), 4),
        "ips_nonzero_fraction": round(sum(value != 0 for value in weighted) / len(weighted), 4),
    }


def run(count: int = 500, seed: int = 20261108) -> dict[str, Any]:
    traces = build_trajectories(count=count, seed=seed)
    split = int(len(traces) * 0.5)
    train, test = traces[:split], traces[split:]
    bandit = train_bandit(train, seed=seed)
    random_rng = random.Random(seed + 1)
    random_policy = lambda state: random_rng.choice(ACTIONS)
    # Abstain on an unrecognized service family; the fixture contains none in
    # this first pass, so this reports whether a safe fallback costs anything.
    abstention_policy = lambda state: None if "synthetic" not in state.get("summary", "") else heuristic_policy(state)
    policies: dict[str, Callable[[dict[str, Any]], str | None]] = {
        "heuristic": heuristic_policy,
        "contextual_ucb": lambda state: bandit.select(state, explore=False),
        "random": random_policy,
        "abstention_fallback": abstention_policy,
    }
    logged = make_logged_data(test, seed=seed + 2)
    results: dict[str, Any] = {"seed": seed, "environment": "synthetic-keyword-observation-v1", "train": len(train), "test": len(test), "policies": {}}
    for name, policy in policies.items():
        results["policies"][name] = {"direct_replay": score_direct(test, policy), "ips": ips_estimate(logged, policy)}
    results["logging_policy"] = {"name": "uniform-random", "propensity": round(1.0 / len(ACTIONS), 6), "rows": len(logged)}
    return results


if __name__ == "__main__":
    output = run()
    Path(__file__).with_name("offline_bandit_results.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in output.items() if key != "logging_policy"}, ensure_ascii=False, indent=2))
