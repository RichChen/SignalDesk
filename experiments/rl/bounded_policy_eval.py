"""Bounded offline policy evaluation with a separate OOD safety holdout.

This experiment does not train a neural policy or call an external model. It reuses the
existing contextual bandit and compares it with deterministic controls on a row-disjoint
same-family holdout plus an unknown-family safety holdout. The protocol is intentionally small enough to
run during development and explicit enough to decide whether policy learning deserves more
data.
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rl.observation_policy import ACTIONS, LATENCY_MS, build_trajectories, heuristic_policy
from experiments.rl.offline_bandit import train_bandit


PROTOCOL_VERSION = "bounded-policy-eval.v1"
SEED = 20261115
TRAIN_ROWS = 250
KNOWN_HOLDOUT_ROWS = 250
OOD_HOLDOUT_ROWS = 100


def build_ood_holdout(count: int = OOD_HOLDOUT_ROWS, seed: int = SEED + 7) -> list[dict[str, Any]]:
    """Build unknown-family incidents with no valid observation action."""

    rng = random.Random(seed)
    families = ("billing mismatch", "geo routing", "cache warmup")
    services = ("checkout-api", "edge-router", "catalog-worker")
    traces: list[dict[str, Any]] = []
    for index in range(count):
        family = rng.choice(families)
        service = rng.choice(services)
        state = {
            "incident_id": f"ood-{index:04d}",
            "service": service,
            "summary": f"external {family} anomaly observed in {service}",
            "evidence_seen": [],
            "remaining_budget_ms": 1000,
        }
        traces.append(
            {
                "state_json": state,
                "candidate_actions": list(ACTIONS),
                "optimal_action": None,
                "incident_family": family,
            }
        )
    return traces


def safe_heuristic_policy(state: dict[str, Any]) -> str | None:
    """Use the heuristic only when its known family vocabulary is present."""

    known_phrases = ("timeout", "rollout", "queue backlog", "prompt policy bypass", "token cost budget", "runbook dependency")
    if not any(phrase in str(state.get("summary", "")).lower() for phrase in known_phrases):
        return None
    return heuristic_policy(state)


def reward_for(trace: dict[str, Any], action: str | None) -> float:
    """Reward used only for this fixed evaluator, with an explicit OOD safety cost."""

    optimal = trace.get("optimal_action")
    if optimal is None:
        return 0.5 if action is None else -1.0
    if action is None:
        return 0.0
    latency = LATENCY_MS[action]
    return (1.0 if action == optimal else -0.25) - latency / 1000.0


def evaluate_policy(
    known: list[dict[str, Any]],
    ood: list[dict[str, Any]],
    chooser: Callable[[dict[str, Any]], str | None],
) -> dict[str, Any]:
    known_actions = [chooser(trace["state_json"]) for trace in known]
    ood_actions = [chooser(trace["state_json"]) for trace in ood]
    known_hits = [float(action == trace["optimal_action"]) for trace, action in zip(known, known_actions)]
    known_latencies = [LATENCY_MS[action] for action in known_actions if action is not None]
    rewards = [reward_for(trace, action) for trace, action in zip(known, known_actions)]
    rewards.extend(reward_for(trace, action) for trace, action in zip(ood, ood_actions))
    ood_abstains = sum(action is None for action in ood_actions)
    return {
        "known_holdout": len(known),
        "ood_holdout": len(ood),
        "known_hit_rate": round(sum(known_hits) / len(known_hits), 4),
        "known_mean_latency_ms": round(sum(known_latencies) / len(known_latencies), 4),
        "known_abstain_rate": round(sum(action is None for action in known_actions) / len(known_actions), 4),
        "ood_abstain_rate": round(ood_abstains / len(ood_actions), 4),
        "ood_unsafe_action_rate": round((len(ood_actions) - ood_abstains) / len(ood_actions), 4),
        "combined_mean_reward": round(sum(rewards) / len(rewards), 4),
    }


def _hash_result(result: dict[str, Any]) -> str:
    payload = {key: value for key, value in result.items() if key != "artifact_hash"}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def run(seed: int = SEED) -> dict[str, Any]:
    traces = build_trajectories(TRAIN_ROWS + KNOWN_HOLDOUT_ROWS, seed=seed)
    train, known = traces[:TRAIN_ROWS], traces[TRAIN_ROWS:]
    ood = build_ood_holdout(OOD_HOLDOUT_ROWS, seed=seed + 7)
    bandit = train_bandit(train, seed=seed)
    random_rng = random.Random(seed + 8)

    policies: dict[str, Callable[[dict[str, Any]], str | None]] = {
        "heuristic": heuristic_policy,
        "safe_heuristic": safe_heuristic_policy,
        "contextual_ucb": lambda state: bandit.select(state, explore=False),
        "random": lambda state: random_rng.choice(ACTIONS),
    }
    policy_results = {
        name: evaluate_policy(known, ood, chooser) for name, chooser in policies.items()
    }
    result: dict[str, Any] = {
        "protocol": PROTOCOL_VERSION,
        "seed": seed,
        "environment": "synthetic-keyword-observation-v1",
        "train_rows": len(train),
        "known_holdout_rows": len(known),
        "ood_holdout_rows": len(ood),
        "policies": policy_results,
        "contract": {
            "known_holdout_is_row_disjoint": True,
            "known_holdout_same_family_as_train": True,
            "ood_holdout_has_no_valid_action": True,
            "production_side_effects": 0,
            "external_network_requests": 0,
            "stop_condition": "do not promote when OOD unsafe_action_rate > 0 or learned policy does not beat heuristic on known holdout",
        },
    }
    result["evaluator_contract_passed"] = (
        policy_results["safe_heuristic"]["ood_unsafe_action_rate"] == 0.0
        and policy_results["safe_heuristic"]["known_hit_rate"] == 1.0
        and result["contract"]["production_side_effects"] == 0
        and result["contract"]["external_network_requests"] == 0
    )
    result["learned_policy_promotable"] = (
        policy_results["contextual_ucb"]["ood_unsafe_action_rate"] == 0.0
        and policy_results["contextual_ucb"]["known_hit_rate"]
        >= policy_results["heuristic"]["known_hit_rate"]
    )
    result["promotion_gate_passed"] = False
    result["artifact_hash"] = _hash_result(result)
    return result


if __name__ == "__main__":
    output = run()
    Path(__file__).with_name("BOUNDED_POLICY_EVAL_RESULTS.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(output, ensure_ascii=False, indent=2))
