from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Sequence

from .db import Database, utc_now


@dataclass(frozen=True)
class ObservationCandidate:
    name: str
    read_only: bool = True
    expected_cost: float = 0.0


def state_hash(state: dict[str, Any]) -> str:
    """Hash the exact decision context for deterministic offline replay."""
    payload = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def candidate_names(candidates: Sequence[ObservationCandidate | str]) -> list[str]:
    return [item.name if isinstance(item, ObservationCandidate) else str(item) for item in candidates]


class ObservationDecisionLogger:
    """Write typed, replayable read-only policy decisions to the event store."""

    def __init__(self, db: Database, policy_name: str = "heuristic-observation-selector", policy_version: str = "v0"):
        self.db = db
        self.policy_name = policy_name
        self.policy_version = policy_version

    def record(
        self,
        *,
        incident_id: str,
        run_id: str | None,
        state: dict[str, Any],
        candidates: Sequence[ObservationCandidate | str],
        chosen_action: str,
        observation_ids: Sequence[str] = (),
        latency_ms: float = 0.0,
        token_cost: float = 0.0,
        reward: float = 0.0,
        done: bool = False,
        outcome: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        names = candidate_names(candidates)
        if chosen_action not in names:
            raise ValueError("chosen_action must be one of candidates")
        decision = {
            "id": f"decision-{uuid.uuid4().hex[:12]}",
            "incident_id": incident_id,
            "run_id": run_id,
            "state_hash": state_hash(state),
            "state_json": state,
            "candidate_actions": names,
            "chosen_action": chosen_action,
            "observation_ids": list(observation_ids),
            "policy_name": self.policy_name,
            "policy_version": self.policy_version,
            "latency_ms": round(float(latency_ms), 3),
            "token_cost": round(float(token_cost), 6),
            "reward": round(float(reward), 6),
            "done": bool(done),
            "outcome": outcome or {},
            "created_at": utc_now(),
        }
        self.db.add_policy_decision(decision)
        return decision

    def record_timed(
        self,
        *,
        incident_id: str,
        run_id: str | None,
        state: dict[str, Any],
        candidates: Sequence[ObservationCandidate | str],
        chosen_action: str,
        observation_ids: Sequence[str],
        operation: Any,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        result = operation()
        latency_ms = (time.perf_counter() - started) * 1000
        return self.record(
            incident_id=incident_id,
            run_id=run_id,
            state=state,
            candidates=candidates,
            chosen_action=chosen_action,
            observation_ids=observation_ids,
            latency_ms=latency_ms,
            outcome={"result_type": type(result).__name__},
        )

    def close_for_run(
        self,
        run_id: str,
        *,
        reward: float,
        outcome: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Close all observation decisions after the incident outcome is known.

        Investigation reaches ``AWAITING_APPROVAL`` before the human decision,
        so the telemetry decision stays open at that point. Approval or
        rejection calls this method with the terminal reward and outcome. The
        terminal marker makes repeated webhook/UI calls idempotent.
        """
        closed: list[dict[str, Any]] = []
        for decision in self.db.list_policy_decisions(run_id=run_id):
            if decision["done"] and decision.get("outcome", {}).get("terminal") is True:
                closed.append(decision)
                continue
            merged = {**decision.get("outcome", {}), **outcome, "terminal": True}
            updated = self.db.update_policy_decision(
                decision["id"], done=True, reward=reward, outcome=merged
            )
            if updated:
                closed.append(updated)
        return closed
