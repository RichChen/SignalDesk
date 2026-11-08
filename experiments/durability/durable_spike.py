from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class InjectedCrash(RuntimeError):
    pass


@dataclass
class Journal:
    path: Path

    def append(self, event: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True) + "\n")

    def events(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line]


@dataclass
class Workflow:
    journal: Journal
    incident_id: str
    state: str = "NEW"
    evidence: list[str] = field(default_factory=list)
    side_effects: set[str] = field(default_factory=set)

    @classmethod
    def recover(cls, journal: Journal, incident_id: str) -> "Workflow":
        workflow = cls(journal, incident_id)
        for event in journal.events():
            if event.get("incident_id") != incident_id:
                continue
            if event["kind"] == "state":
                workflow.state = event["state"]
            elif event["kind"] == "evidence" and event["id"] not in workflow.evidence:
                workflow.evidence.append(event["id"])
            elif event["kind"] == "side_effect":
                workflow.side_effects.add(event["key"])
        return workflow

    def _state(self, state: str) -> None:
        self.state = state
        self.journal.append({"kind": "state", "incident_id": self.incident_id, "state": state})

    def _crash_if(self, fail_at: str | None, current: str) -> None:
        if fail_at == current:
            raise InjectedCrash(current)

    def run(self, fail_at: str | None = None) -> str:
        if self.state == "NEW":
            self._state("TRIAGE")
            self._crash_if(fail_at, "triage")
        if self.state == "TRIAGE":
            self._state("EVIDENCE")
            for source in ("metrics", "logs", "deploy"):
                if source not in self.evidence:
                    self.evidence.append(source)
                    self.journal.append({"kind": "evidence", "incident_id": self.incident_id, "id": source})
            self._crash_if(fail_at, "evidence")
        if self.state == "EVIDENCE":
            self._state("WAITING_APPROVAL")
            self._crash_if(fail_at, "approval_wait")
        if self.state == "WAITING_APPROVAL":
            return self.state
        return self.state

    def approve(self) -> str:
        self._state("APPROVED")
        if "pause-rollout" not in self.side_effects:
            self.side_effects.add("pause-rollout")
            self.journal.append({"kind": "side_effect", "incident_id": self.incident_id, "key": "pause-rollout"})
        self._state("COMPLETED")
        return self.state


def run_case(name: str, fail_at: str | None = None, duplicate_webhook: bool = False, duplicate_approval: bool = False) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "journal.jsonl"
        journal = Journal(path)
        first = Workflow(journal, "inc-1")
        try:
            first.run(fail_at)
        except InjectedCrash:
            pass
        if duplicate_webhook:
            recovered_duplicate = Workflow.recover(journal, "inc-1")
            recovered_duplicate.run()
        recovered = Workflow.recover(journal, "inc-1")
        recovered.run()
        recovered.approve()
        if duplicate_approval:
            recovered.approve()
        events = journal.events()
        return {
            "case": name,
            "status": recovered.state,
            "evidence": len(recovered.evidence),
            "side_effect_count": len([event for event in events if event.get("kind") == "side_effect"]),
            "event_count": len(events),
            "journal_bytes": path.stat().st_size,
            "duplicate_safe": len([event for event in events if event.get("kind") == "side_effect"]) == 1 and len(recovered.evidence) == 3,
        }


def main() -> None:
    cases = [
        run_case("normal"),
        run_case("crash_triage", "triage"),
        run_case("crash_evidence", "evidence"),
        run_case("crash_approval_wait", "approval_wait"),
        run_case("duplicate_webhook", duplicate_webhook=True),
        run_case("duplicate_approval", duplicate_approval=True),
    ]
    print(json.dumps(cases, indent=2))


if __name__ == "__main__":
    main()

