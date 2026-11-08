"""Small, dependency-free orchestration spike for SignalDesk.

The goal is to make control-flow semantics measurable before choosing a graph
framework. The FSM owns policy and produces a JSON checkpoint after every step.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any, Callable


@dataclass
class Evidence:
    source: str
    claim: str
    detail: str
    citation: str


@dataclass
class State:
    incident_id: str
    summary: str
    step: str = "triage"
    status: str = "RUNNING"
    evidence: list[Evidence] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    diagnosis: str | None = None
    pending_action: str | None = None
    approved: bool | None = None

    def checkpoint(self) -> str:
        payload = asdict(self)
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_checkpoint(cls, payload: str) -> "State":
        raw = json.loads(payload)
        raw["evidence"] = [Evidence(**item) for item in raw.get("evidence", [])]
        return cls(**raw)


class ExplicitFSM:
    """The control plane used as the baseline for a graph-framework spike."""

    def __init__(self, observations: dict[str, Evidence] | None = None):
        self.observations = observations or {
            "metrics": Evidence("metrics", "Error rate crossed the alert threshold", "5xx=18% over 10 minutes", "metrics:http_5xx_rate:10m"),
            "logs": Evidence("logs", "Template dependency requests are timing out", "184 upstream timeout entries", "logs:upstream_timeout:184"),
            "deploy": Evidence("deploy", "A rollout preceded the first symptom", "version 2026.11.07.3 deployed 7 minutes before alert", "deploy:notification-api:2026.11.07.3"),
        }

    def run_until_pause(self, state: State, stop_after: str | None = None) -> State:
        while state.status == "RUNNING":
            if state.step == "triage":
                self._triage(state)
            elif state.step == "evidence":
                self._evidence(state)
            elif state.step == "verify":
                self._verify(state)
            elif state.step == "synthesize":
                self._synthesize(state)
            elif state.step == "approval":
                self._approval(state)
            else:
                raise ValueError(f"unknown step: {state.step}")
            if stop_after and state.step == stop_after:
                break
        return state

    def resume(self, checkpoint: str, approved: bool) -> State:
        state = State.from_checkpoint(checkpoint)
        if state.status != "WAITING_APPROVAL":
            raise ValueError("checkpoint is not waiting for approval")
        state.approved = approved
        state.events.append({"step": "approval", "event": "decision", "approved": approved})
        state.status = "COMPLETED" if approved else "REJECTED"
        state.step = "done"
        return state

    def _advance(self, state: State, next_step: str) -> None:
        state.events.append({"step": state.step, "event": "completed", "next": next_step})
        state.step = next_step

    def _triage(self, state: State) -> None:
        state.events.append({"step": "triage", "event": "normalized", "severity": "SEV2"})
        self._advance(state, "evidence")

    def _evidence(self, state: State) -> None:
        def read(key: str) -> Evidence:
            return self.observations[key]

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(read, ("metrics", "logs", "deploy")))
        known = {item.citation for item in state.evidence}
        for item in results:
            if item.citation not in known:
                state.evidence.append(item)
        state.events.append({"step": "evidence", "event": "fan_out", "sources": [item.source for item in results]})
        self._advance(state, "verify")

    def _verify(self, state: State) -> None:
        complete = len({item.source for item in state.evidence}) >= 3
        state.events.append({"step": "verify", "event": "evidence_check", "complete": complete, "count": len(state.evidence)})
        if not complete:
            state.status = "FAILED"
            return
        self._advance(state, "synthesize")

    def _synthesize(self, state: State) -> None:
        state.diagnosis = "A dependency timeout was introduced or amplified by the latest rollout."
        state.events.append({"step": "synthesize", "event": "diagnosis_ready", "citations": [item.citation for item in state.evidence]})
        self._advance(state, "approval")

    def _approval(self, state: State) -> None:
        state.pending_action = "pause_latest_rollout"
        state.status = "WAITING_APPROVAL"
        state.events.append({"step": "approval", "event": "interrupt", "action": state.pending_action})


def run_crash_replay() -> dict[str, Any]:
    """Simulate a process crash after evidence and resume from JSON only."""
    first = ExplicitFSM()
    state = State("inc-spike", "notification api error storm")
    first.run_until_pause(state, stop_after="verify")
    checkpoint = state.checkpoint()
    restored = State.from_checkpoint(checkpoint)
    second = ExplicitFSM()
    second.run_until_pause(restored)
    resumed = second.resume(restored.checkpoint(), approved=True)
    return {
        "checkpoint_bytes": len(checkpoint),
        "evidence_count": len(resumed.evidence),
        "unique_citations": len({item.citation for item in resumed.evidence}),
        "status": resumed.status,
        "event_count": len(resumed.events),
    }


if __name__ == "__main__":
    result = run_crash_replay()
    print(json.dumps(result, indent=2))

