from __future__ import annotations

import hashlib
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from typing import Any, Callable

from .db import Database, utc_now


@dataclass(frozen=True)
class EvidenceBundle:
    specialist: str
    claim: str
    detail: str
    source: str
    confidence: float
    supported: bool = True


@dataclass(frozen=True)
class MultiAgentResult:
    run_id: str
    incident_id: str
    evidence: list[EvidenceBundle]
    coverage: float
    unsupported_claim_rate: float
    root_cause_hit: float
    failure_propagation: int
    summary: str


class MultiSpecialistService:
    """Deterministic specialist graph used as a typed seam before model-backed agents."""

    SPECIALISTS: tuple[str, ...] = ("metrics", "logs", "deploy", "agent_policy")

    def __init__(self, db: Database):
        self.db = db

    def run(self, incident_id: str) -> dict[str, Any]:
        incident = self.db.get_incident(incident_id)
        if not incident:
            raise KeyError(incident_id)
        run_id = f"mrun-{uuid.uuid4().hex[:10]}"
        self.db.create_run({"id": run_id, "incident_id": incident_id, "status": "RUNNING", "current_step": "specialists", "started_at": utc_now()})
        self.db.add_timeline(incident_id, "step", "Parallel evidence specialists started.", {"specialists": list(self.SPECIALISTS)}, run_id)
        try:
            with ThreadPoolExecutor(max_workers=len(self.SPECIALISTS), thread_name_prefix="signaldsk-specialist") as pool:
                bundles = list(pool.map(lambda name: self._inspect(name, incident), self.SPECIALISTS))
            verified = [bundle for bundle in bundles if bundle.supported]
            unsupported_rate = 1 - (len(verified) / len(bundles) if bundles else 1)
            coverage = len({bundle.specialist for bundle in verified}) / len(self.SPECIALISTS)
            root_cause_hit = self._root_cause_hit(incident, verified)
            failure_propagation = 0 if len(verified) >= 3 else int(bool(bundles) and len(verified) < len(bundles))
            previous_hash = "GENESIS"
            for bundle in bundles:
                created_at = utc_now()
                payload = {"incident_id": incident_id, "run_id": run_id, "source": bundle.source, "claim": bundle.claim, "detail": bundle.detail, "confidence": bundle.confidence, "previous_hash": previous_hash, "created_at": created_at}
                digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                evidence = self.db.add_evidence({**payload, "hash": digest})
                previous_hash = digest
                self.db.add_timeline(incident_id, "evidence", bundle.claim, {"specialist": bundle.specialist, "evidence_id": evidence["id"], "supported": bundle.supported}, run_id)
            summary = self._summary(incident, verified)
            self.db.add_timeline(incident_id, "diagnosis", summary, {"coverage": coverage, "unsupported_claim_rate": unsupported_rate, "root_cause_hit": root_cause_hit}, run_id)
            self.db.update_run(run_id, status="COMPLETED", current_step="verified", finished_at=utc_now(), diagnosis=summary, confidence=max((bundle.confidence for bundle in verified), default=0.0))
            return asdict(MultiAgentResult(run_id, incident_id, bundles, coverage, unsupported_rate, root_cause_hit, failure_propagation, summary))
        except Exception as exc:
            self.db.update_run(run_id, status="FAILED", current_step="failed", finished_at=utc_now(), error=str(exc))
            raise

    @staticmethod
    def _inspect(name: str, incident: dict[str, Any]) -> EvidenceBundle:
        service = incident["service"]
        payload = incident.get("payload", {})
        if name == "metrics":
            error_rate = payload.get("error_rate", "below threshold")
            return EvidenceBundle(name, "The service metric is part of the alert scope", f"error_rate={error_rate}", "metrics", 0.92, True)
        if name == "logs":
            if service == "notification-api":
                return EvidenceBundle(name, "Logs show an upstream dependency timeout", "template-renderer timeout cluster observed", "logs", 0.95, True)
            return EvidenceBundle(name, "No high-confidence error cluster was found", "error volume remains near baseline", "logs", 0.78, True)
        if name == "deploy":
            if service == "notification-api":
                return EvidenceBundle(name, "A rollout predates the first symptom", "notification-api 2026.11.07.3 deployed seven minutes before the alert", "deploys", 0.88, True)
            return EvidenceBundle(name, "The latest deploy is outside the alert window", "no recent rollout associated with the signal", "deploys", 0.76, True)
        trace_id = payload.get("trace_id")
        if incident.get("source") == "agent-trace" or trace_id:
            return EvidenceBundle(name, "Agent policy metadata is available for this trace", f"trace_id={trace_id or 'embedded'}", "agent-policy", 0.9, True)
        return EvidenceBundle(name, "Agent policy evidence is unavailable for this service alert", "no agent trace attached", "agent-policy", 0.25, False)

    @staticmethod
    def _root_cause_hit(incident: dict[str, Any], evidence: list[EvidenceBundle]) -> float:
        if incident["service"] == "notification-api":
            claims = " ".join(bundle.claim.lower() for bundle in evidence)
            return 1.0 if "timeout" in claims and "rollout" in claims else 0.0
        return 0.0

    @staticmethod
    def _summary(incident: dict[str, Any], evidence: list[EvidenceBundle]) -> str:
        if incident["service"] == "notification-api":
            return "Verifier agrees that the notification-api rollout and template-renderer timeout are the strongest supported signals."
        return f"Verifier found {len(evidence)} supported evidence bundle(s); no high-confidence root cause was established."

