"""Offline replay gate for the read-only observation policy.

This is a deterministic toy environment used to validate the trajectory
contract before collecting real incident labels. It does not train or deploy
an RL policy and it does not claim that keyword heuristics transfer to real
operations.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from pathlib import Path
from typing import Any, Callable


ACTIONS = ("metrics", "logs", "deploy", "queue", "policy", "runbook")
CASES = (
    ("timeout", "logs"),
    ("rollout", "deploy"),
    ("queue backlog", "queue"),
    ("prompt policy bypass", "policy"),
    ("token cost budget", "metrics"),
    ("runbook dependency", "runbook"),
)
LATENCY_MS = {"metrics": 18.0, "logs": 32.0, "deploy": 24.0, "queue": 20.0, "policy": 16.0, "runbook": 12.0}


def _hash_state(state: dict[str, Any]) -> str:
    encoded = json.dumps(state, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def build_trajectories(count: int = 500, seed: int = 20261108) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    traces: list[dict[str, Any]] = []
    for index in range(count):
        signal, optimal = rng.choice(CASES)
        distractor = rng.choice([" normal health", " after a deploy", " with no database saturation"])
        state = {
            "incident_id": f"replay-{index:04d}",
            "service": rng.choice(["notification-api", "agent-runtime", "search-index"]),
            "summary": f"synthetic {signal} signal{distractor}",
            "evidence_seen": [],
            "remaining_budget_ms": 1000,
        }
        traces.append({
            "state_hash": _hash_state(state),
            "state_json": state,
            "candidate_actions": list(ACTIONS),
            "optimal_action": optimal,
            "incident_family": signal,
            "outcome": {"root_cause": signal},
            "done": True,
            "policy_version": "fixture-v1",
        })
    return traces


def heuristic_policy(state: dict[str, Any]) -> str:
    summary = state["summary"].lower()
    for phrase, action in CASES:
        if phrase in summary:
            return action
    return "runbook"


def random_policy(_: dict[str, Any], rng: random.Random) -> str:
    return rng.choice(ACTIONS)


def score(traces: list[dict[str, Any]], chooser: Callable[[dict[str, Any]], str]) -> dict[str, float]:
    rewards: list[float] = []
    hits: list[float] = []
    latencies: list[float] = []
    for trace in traces:
        action = chooser(trace["state_json"])
        hit = float(action == trace["optimal_action"])
        latency = LATENCY_MS[action]
        rewards.append(hit - latency / 1000.0)
        hits.append(hit)
        latencies.append(latency)
    mean_reward = sum(rewards) / len(rewards)
    variance = sum((value - mean_reward) ** 2 for value in rewards) / max(1, len(rewards) - 1)
    stderr = math.sqrt(variance / len(rewards))
    return {
        "trajectories": float(len(traces)),
        "hit_rate": round(sum(hits) / len(hits), 4),
        "mean_reward": round(mean_reward, 4),
        "p50_latency_ms": sorted(latencies)[len(latencies) // 2],
        "reward_ci95_low": round(mean_reward - 1.96 * stderr, 4),
        "reward_ci95_high": round(mean_reward + 1.96 * stderr, 4),
    }


def run(count: int = 500, seed: int = 20261108) -> dict[str, Any]:
    traces = build_trajectories(count, seed)
    random_rng = random.Random(seed + 1)
    return {
        "seed": seed,
        "environment": "synthetic-keyword-observation-v1",
        "trajectories": traces,
        "policies": {
            "heuristic": score(traces, heuristic_policy),
            "random": score(traces, lambda state: random_policy(state, random_rng)),
        },
    }


if __name__ == "__main__":
    result = run()
    path = Path(__file__).with_name("trajectories.json")
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"seed": result["seed"], "policies": result["policies"]}, indent=2))
