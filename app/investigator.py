from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from typing import Any, Callable

from .db import Database, utc_now
from .citation_gate import sources_from_evidence, validate_citations
from .model_provider import DeterministicMockProvider, ModelProvider
from .retrieval import RunbookRetriever
from .telemetry import DemoTelemetry


class InvestigationEngine:
    STEPS = ["triage", "telemetry", "runbook", "synthesis", "policy_gate"]

    def __init__(self, db: Database, telemetry: DemoTelemetry | None = None, sleeper: Callable[[float], None] = time.sleep, provider: ModelProvider | None = None):
        self.db = db
        self.telemetry = telemetry or DemoTelemetry()
        self.retriever = RunbookRetriever(db)
        self.sleeper = sleeper
        self.provider = provider or DeterministicMockProvider()

    def start(self, incident_id: str) -> dict[str, Any]:
        incident = self.db.get_incident(incident_id)
        if not incident:
            raise KeyError(incident_id)
        run = {"id": f"run-{uuid.uuid4().hex[:10]}", "incident_id": incident_id, "status": "QUEUED", "current_step": "queued", "started_at": utc_now()}
        self.db.create_run(run)
        self.db.update_incident(incident_id, status="INVESTIGATING")
        thread = threading.Thread(target=self.run, args=(run["id"],), daemon=True)
        thread.start()
        return run

    def run(self, run_id: str) -> None:
        run = self.db.get_run(run_id)
        if not run:
            return
        incident = self.db.get_incident(run["incident_id"])
        if not incident:
            self.db.update_run(run_id, status="FAILED", error="incident missing", finished_at=utc_now())
            return
        previous_hash = "GENESIS"
        try:
            self.db.update_run(run_id, status="RUNNING", current_step="triage")
            self._event(incident, run_id, "step", "Triage normalized the alert and set investigation scope.", {"severity": incident["severity"]})
            self.sleeper(0.08)

            self.db.update_run(run_id, current_step="telemetry")
            self._event(incident, run_id, "step", "Read-only telemetry sweep started across metrics, logs, health, and deploys.")
            observations = self.telemetry.inspect(incident)
            for observation in observations:
                evidence, previous_hash = self._evidence(incident, run_id, observation.source, observation.claim, observation.detail, observation.confidence, previous_hash)
                self._event(incident, run_id, "evidence", observation.claim, {"evidence_id": evidence["id"], "source": observation.source})
            self.sleeper(0.08)

            self.db.update_run(run_id, current_step="runbook")
            query = f"{incident['summary']} {' '.join(item.claim for item in observations)}"
            runbooks = self.retriever.search(query, incident["service"])
            self._event(incident, run_id, "step", f"Retrieved {len(runbooks)} runbook(s) using service and symptom signals.", {"runbooks": [book["id"] for book in runbooks]})
            if runbooks:
                book = runbooks[0]
                evidence, previous_hash = self._evidence(incident, run_id, "runbook", "A matching runbook exists for this failure shape", book["title"], 0.86, previous_hash)
                self._event(incident, run_id, "evidence", "Runbook matched", {"evidence_id": evidence["id"], "runbook_id": book["id"]})
            self.sleeper(0.08)

            self.db.update_run(run_id, current_step="synthesis")
            synthesis = self.provider.synthesize(incident, observations, runbooks)
            diagnosis, confidence = synthesis.diagnosis, synthesis.confidence
            citation_report = validate_citations(
                synthesis.citations,
                sources_from_evidence(observations, runbooks),
            )
            accepted_citations = citation_report["accepted"]
            evidence, previous_hash = self._evidence(incident, run_id, "synthesis", "Most likely contributing factor", diagnosis, confidence, previous_hash)
            self._event(
                incident,
                run_id,
                "diagnosis",
                diagnosis,
                {
                    "evidence_id": evidence["id"],
                    "confidence": confidence,
                    "provider": getattr(self.provider, "name", "unknown"),
                    "citations": accepted_citations,
                    "citation_gate": citation_report,
                },
            )
            self.sleeper(0.08)

            self.db.update_run(run_id, current_step="policy_gate")
            if incident["service"] == "notification-api":
                label = "Pause the latest rollout"
                description = "Create an approval-gated change request to pause notification-api rollout 2026.11.07.3 and compare dependency latency."
            else:
                label = "Schedule a follow-up check"
                description = "Create a low-risk follow-up task to verify search freshness and consumer health in 15 minutes."
            action = {"id": f"action-{uuid.uuid4().hex[:10]}", "incident_id": incident["id"], "run_id": run_id, "label": label, "description": description, "risk": "medium" if incident["service"] == "notification-api" else "low", "status": "PENDING", "created_at": utc_now()}
            self.db.add_action(action)
            self._event(incident, run_id, "approval", "A medium-risk action is waiting for human approval; no mutation was executed.", {"action_id": action["id"]})
            self.db.update_run(run_id, status="AWAITING_APPROVAL", current_step="policy_gate", diagnosis=diagnosis, confidence=confidence)
            self.db.update_incident(incident["id"], status="AWAITING_APPROVAL")
        except Exception as exc:  # pragma: no cover - defensive worker boundary
            self.db.update_run(run_id, status="FAILED", current_step="failed", error=str(exc), finished_at=utc_now())
            self._event(incident, run_id, "error", "Investigation failed before completion.", {"error": str(exc)})

    def _event(self, incident: dict[str, Any], run_id: str, kind: str, message: str, metadata: dict[str, Any] | None = None) -> None:
        self.db.add_timeline(incident["id"], kind, message, metadata, run_id)

    def _evidence(self, incident: dict[str, Any], run_id: str, source: str, claim: str, detail: str, confidence: float, previous_hash: str) -> tuple[dict[str, Any], str]:
        created_at = utc_now()
        payload = {"incident_id": incident["id"], "run_id": run_id, "source": source, "claim": claim, "detail": detail, "confidence": confidence, "previous_hash": previous_hash, "created_at": created_at}
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        evidence = self.db.add_evidence({**payload, "hash": digest})
        return evidence, digest

