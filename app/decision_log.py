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
        decision_id: str | None = None,
    ) -> dict[str, Any]:
        names = candidate_names(candidates)
        if chosen_action not in names:
            raise ValueError("chosen_action must be one of candidates")
        decision = {
            "id": decision_id or f"decision-{uuid.uuid4().hex[:12]}",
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
        return self.db.add_policy_decision(decision, reuse_existing=decision_id is not None)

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
        terminal: bool = True,
    ) -> list[dict[str, Any]]:
        """Close all observation decisions after the incident outcome is known.

        Investigation reaches ``AWAITING_APPROVAL`` before the human decision,
        so the telemetry decision stays open at that point. Approval or
        rejection calls this method with the terminal reward and outcome. The
        terminal marker makes repeated webhook/UI calls idempotent.

        ``terminal=False`` exists for a genuine intermediate state: an approval that is
        waiting for a second approver. Closing it as terminal would freeze a reward that does
        not describe the action's fate yet, and leaving it open with no way to close later
        would lose the record. A non-terminal close can be overwritten by a later terminal one.
        """

        closed: list[dict[str, Any]] = []
        for decision in self.db.list_policy_decisions(run_id=run_id):
            if decision["done"] and decision.get("outcome", {}).get("terminal") is True:
                # A terminal decision is immutable through this path. Repeated webhook or UI
                # calls must not be able to rewrite a recorded outcome — that is the whole
                # point of the terminal marker. A genuine change of fact (an executed action
                # that was later rolled back) goes through ``revise_for_run`` instead, which is
                # called by the one endpoint that knows a revision happened.
                closed.append(decision)
                continue
            merged = {**decision.get("outcome", {}), **outcome, "terminal": terminal}
            updated = self.db.update_policy_decision(
                decision["id"], done=True, reward=reward, outcome=merged
            )
            if updated:
                closed.append(updated)
        return closed

    def revise_for_run(
        self,
        run_id: str,
        *,
        reward: float,
        outcome: dict[str, Any],
        reason: str,
    ) -> list[dict[str, Any]]:
        """Overwrite a terminal decision because the facts changed.

        Separate from ``close_for_run`` on purpose. Closing is idempotent and refuses to touch a
        terminal decision; revising is an explicit act that must name the reason. Keeping them
        apart means a duplicate approve click cannot rewrite a reward, while a rollback can
        still correct one that is no longer true.
        """

        revised: list[dict[str, Any]] = []
        for decision in self.db.list_policy_decisions(run_id=run_id):
            prior = decision.get("outcome", {}) or {}
            merged = {
                **prior,
                **outcome,
                "terminal": True,
                "revisions": int(prior.get("revisions") or 0) + 1,
                "revision_reason": reason,
            }
            updated = self.db.update_policy_decision(
                decision["id"], done=True, reward=reward, outcome=merged
            )
            if updated:
                revised.append(updated)
        return revised
