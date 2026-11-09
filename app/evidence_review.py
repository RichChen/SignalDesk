from __future__ import annotations

from typing import Any

from .db import Database


class EvidenceReviewService:
    """Read-only, deterministic aggregation of incident evidence decisions."""

    def __init__(self, db: Database):
        self.db = db

    def review(self, incident_id: str, run_id: str | None = None) -> dict[str, Any]:
        evidence = self.db.list_evidence(incident_id, run_id)
        timeline = self.db.list_timeline(incident_id, run_id)
        citation_gate = self._latest_citation_gate(timeline)
        memory_review = self._latest_memory_review(timeline)

        accepted = list(citation_gate.get("accepted", []))
        rejected = [dict(item) for item in citation_gate.get("rejected", [])]
        reasons: list[str] = []
        abstain = False

        if citation_gate:
            for item in rejected:
                reasons.append(f"citation:{item.get('source_id')}:{item.get('reason')}")
        else:
            reasons.append("citation:no_gate_recorded")
            abstain = True

        if memory_review:
            decision = str(memory_review.get("decision", "")).lower()
            reason = str(memory_review.get("reason", "unknown"))
            if decision == "selected":
                selected_id = memory_review.get("selected_memory_id")
                if selected_id and selected_id not in accepted:
                    accepted.append(selected_id)
            elif decision == "abstain":
                abstain = True
                reasons.append(f"memory:{reason}")
            else:
                reasons.append(f"memory:unrecognized_decision:{decision or 'missing'}")
                abstain = True
        else:
            reasons.append("memory:no_review_recorded")
            abstain = True

        if abstain:
            status = "abstain"
        elif rejected:
            status = "rejected"
        elif accepted:
            status = "accepted"
        else:
            status = "abstain"

        return {
            "incident_id": incident_id,
            "run_id": run_id,
            "status": status,
            "accepted": accepted,
            "rejected": rejected,
            "abstain": abstain,
            "reasons": reasons,
            "citation_gate": citation_gate or None,
            "memory_review": memory_review,
            "evidence": evidence,
            "timeline": [item for item in timeline if item["kind"] in {"diagnosis", "memory_review"}],
        }

    @staticmethod
    def _latest_citation_gate(timeline: list[dict[str, Any]]) -> dict[str, Any]:
        for item in reversed(timeline):
            metadata = item.get("metadata") or {}
            gate = metadata.get("citation_gate")
            if isinstance(gate, dict):
                return gate
        return {}

    @staticmethod
    def _latest_memory_review(timeline: list[dict[str, Any]]) -> dict[str, Any] | None:
        for item in reversed(timeline):
            if item.get("kind") != "memory_review":
                continue
            metadata = item.get("metadata") or {}
            if isinstance(metadata, dict):
                return metadata
        return None
