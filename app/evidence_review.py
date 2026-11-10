from __future__ import annotations

import hashlib
import json
from typing import Any

from .db import Database

GENESIS_HASH = "GENESIS"
CLAIM_PREVIEW_LIMIT = 120
RUNBOOK_METADATA_KEYS = ("runbook_id", "runbook_title", "runbook_version", "runbook")


def _safe_metadata(value: Any) -> dict[str, Any]:
    """Normalize stored metadata into a dict without ever raising.

    The evidence table stores metadata as a JSON string. Old or hand-edited rows
    can contain null, malformed JSON, or a non-object document, so every read
    path degrades to an empty dict instead of surfacing a data error.
    """
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _content_digest(item: dict[str, Any], metadata: dict[str, Any]) -> str:
    """Recompute the evidence hash exactly like InvestigationEngine._evidence."""
    payload = {
        "incident_id": item.get("incident_id"),
        "run_id": item.get("run_id"),
        "source": item.get("source"),
        "claim": item.get("claim"),
        "detail": item.get("detail"),
        "confidence": item.get("confidence"),
        "previous_hash": item.get("previous_hash"),
        "created_at": item.get("created_at"),
    }
    if metadata:
        payload["metadata"] = metadata
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class EvidenceReviewService:
    """Read-only, deterministic aggregation of incident evidence decisions."""

    def __init__(self, db: Database):
        self.db = db

    def review(self, incident_id: str, run_id: str | None = None) -> dict[str, Any]:
        evidence = self._list_evidence(incident_id, run_id)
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
            "evidence_provenance": self._evidence_provenance(evidence),
            "timeline": [item for item in timeline if item["kind"] in {"diagnosis", "memory_review"}],
        }

    def _list_evidence(self, incident_id: str, run_id: str | None) -> list[dict[str, Any]]:
        """Read evidence rows, tolerating malformed metadata_json payloads."""
        try:
            return self.db.list_evidence(incident_id, run_id)
        except (TypeError, ValueError):
            return self._list_evidence_tolerant(incident_id, run_id)

    def _list_evidence_tolerant(self, incident_id: str, run_id: str | None) -> list[dict[str, Any]]:
        """Read-only fallback that keeps bad JSON rows inspectable instead of failing."""
        query = "SELECT * FROM evidence WHERE incident_id = ?"
        params: list[Any] = [incident_id]
        if run_id:
            query += " AND run_id = ?"
            params.append(run_id)
        query += " ORDER BY id"
        with self.db.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["metadata"] = _safe_metadata(item.pop("metadata_json", "{}"))
            items.append(item)
        return items

    @staticmethod
    def _evidence_provenance(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Per-record read-only provenance view aligned with the evidence order."""
        entries: list[dict[str, Any]] = []
        expected_previous = GENESIS_HASH
        for item in evidence:
            metadata = _safe_metadata(item.get("metadata"))
            claim = item.get("claim")
            claim_text = "" if claim is None else str(claim)
            runbook_ref = {key: metadata[key] for key in RUNBOOK_METADATA_KEYS if key in metadata}
            entries.append({
                "evidence_id": item.get("id"),
                "source": item.get("source"),
                "claim": claim_text[:CLAIM_PREVIEW_LIMIT],
                "recorded_at": item.get("created_at"),
                "connector": metadata.get("connector") or None,
                "access": metadata.get("access") or None,
                "provider": metadata.get("provider") or None,
                "query": metadata.get("query") or None,
                "hash": item.get("hash"),
                "previous_hash": item.get("previous_hash"),
                "content_hash_valid": item.get("hash") == _content_digest(item, metadata),
                "chain_link_valid": item.get("previous_hash") == expected_previous,
                "runbook_ref": runbook_ref or None,
            })
            expected_previous = item.get("hash")
        return entries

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
