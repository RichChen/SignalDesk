from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from contextvars import ContextVar
from typing import Any, Callable

from .action_executor import KIND_SPECS
from .db import Database, utc_now
from .citation_gate import sources_from_evidence, validate_citations
from .decision_log import ObservationCandidate, ObservationDecisionLogger
from .model_provider import DeterministicMockProvider, ModelProvider, abstention_reason
from .memory import MemoryService
from .retrieval import RunbookRetriever
from .config import settings as default_settings
from .telemetry import TelemetryConnector, correlated_rollout_version
from .telemetry_http import telemetry_from_settings


class RunAlreadyActive(Exception):
    """The incident already has a queued or running investigation."""


class StaleExecution(Exception):
    """A queue worker lost its lease before it could write another run record."""


_LEASE_CONTEXT: ContextVar[tuple[str, str] | None] = ContextVar(
    "investigation_lease", default=None
)


class InvestigationEngine:
    STEPS = ["triage", "telemetry", "runbook", "synthesis", "policy_gate"]

    def __init__(self, db: Database, telemetry: TelemetryConnector | None = None, sleeper: Callable[[float], None] = time.sleep, provider: ModelProvider | None = None, decision_logger: ObservationDecisionLogger | None = None, settings: Any | None = None, dispatch: str = "thread"):
        self.db = db
        self.settings = settings or default_settings
        # "thread" keeps the single-process demo behaviour; "queue" leaves the run for a
        # worker, which is what a multi-process deployment needs.
        self.dispatch = dispatch
        self.telemetry = telemetry or telemetry_from_settings(self.settings)
        self.retriever = RunbookRetriever(db)
        self.sleeper = sleeper
        self.provider = provider or DeterministicMockProvider()
        self.decision_logger = decision_logger or ObservationDecisionLogger(db)
        self.memory_service = MemoryService(db)

    def start(self, incident_id: str) -> dict[str, Any]:
        incident = self.db.get_incident(incident_id)
        if not incident:
            raise KeyError(incident_id)
        run = {"id": f"run-{uuid.uuid4().hex[:10]}", "incident_id": incident_id, "status": "QUEUED", "current_step": "queued", "started_at": utc_now()}
        if not self.db.create_run_if_idle(run, dispatch=self.dispatch):
            # A second concurrent investigation of the same incident would walk the FSM
            # twice and append two chains to one incident. Refusing is the honest answer:
            # the caller can attach to the run already in flight.
            active = [item for item in self.db.list_runs(incident_id) if item["status"] in {"QUEUED", "RUNNING"}]
            raise RunAlreadyActive(active[0]["id"] if active else "")
        if self.dispatch == "thread":
            threading.Thread(target=self.run, args=(run["id"],), daemon=True).start()
        return run

    def run(
        self,
        run_id: str,
        *,
        worker_id: str | None = None,
        lease_token: str | None = None,
    ) -> None:
        lease_context = _LEASE_CONTEXT.set(
            (worker_id, lease_token) if worker_id and lease_token else None
        )
        run = self.db.get_run(run_id)
        if not run or run["status"] not in {"QUEUED", "RUNNING"}:
            _LEASE_CONTEXT.reset(lease_context)
            return
        incident = self.db.get_incident(run["incident_id"])
        if not incident:
            if self._lease_is_current(run_id):
                self.db.update_run(run_id, status="FAILED", error="incident missing", finished_at=utc_now())
            _LEASE_CONTEXT.reset(lease_context)
            return
        # Retries resume the incident-wide chain. Starting at GENESIS again would append a
        # second genesis and make the entire chain unverifiable after crash recovery.
        previous_hash = self.db.evidence_chain_head(incident["id"])
        try:
            self._update_run(run_id, status="RUNNING", current_step="triage")
            self._event(incident, run_id, "step", "Triage normalized the alert and set investigation scope.", {"severity": incident["severity"]})
            self.sleeper(0.08)

            self._update_run(run_id, current_step="telemetry")
            self._event(incident, run_id, "step", "Read-only telemetry sweep started across metrics, logs, health, and deploys.")
            telemetry_started = time.perf_counter()
            observations = self.telemetry.inspect(incident)
            telemetry_latency_ms = (time.perf_counter() - telemetry_started) * 1000
            self._ensure_lease(run_id)
            decision = self.decision_logger.record(
                decision_id=f"decision-{run_id}-telemetry",
                incident_id=incident["id"],
                run_id=run_id,
                state={
                    "incident_id": incident["id"],
                    "service": incident["service"],
                    "severity": incident["severity"],
                    "summary": incident["summary"],
                    "current_step": "telemetry",
                    "evidence_count": 0,
                },
                candidates=[
                    ObservationCandidate("telemetry.inspect", expected_cost=0.0),
                    ObservationCandidate("runbook.search", expected_cost=0.0),
                    ObservationCandidate("ask_human", expected_cost=0.0),
                    ObservationCandidate("stop", expected_cost=0.0),
                ],
                chosen_action="telemetry.inspect",
                observation_ids=[item.source for item in observations],
                latency_ms=telemetry_latency_ms,
                token_cost=0.0,
                reward=float(len(observations)) - telemetry_latency_ms / 1000,
                outcome={"phase": "telemetry", "observation_count": len(observations)},
            )
            for observation in observations:
                evidence, previous_hash = self._evidence(incident, run_id, observation.source, observation.claim, observation.detail, observation.confidence, previous_hash, observation.metadata)
                self._event(incident, run_id, "evidence", observation.claim, {"evidence_id": evidence["id"], "source": observation.source, "connector": observation.metadata.get("connector")})
            self.sleeper(0.08)

            self._update_run(run_id, current_step="runbook")
            query = f"{incident['summary']} {' '.join(item.claim for item in observations)}"
            runbooks = self.retriever.search(query, incident["service"])
            self._event(incident, run_id, "step", f"Retrieved {len(runbooks)} runbook(s) using service and symptom signals.", {"runbooks": [book["id"] for book in runbooks]})
            if runbooks:
                book = runbooks[0]
                evidence, previous_hash = self._evidence(incident, run_id, "runbook", "A matching runbook exists for this failure shape", book["title"], 0.86, previous_hash)
                self._event(incident, run_id, "evidence", "Runbook matched", {"evidence_id": evidence["id"], "runbook_id": book["id"]})
            memory_review = self.memory_service.assess_key(
                incident["service"], tenant_id=incident.get("tenant_id")
            )
            self._event(
                incident,
                run_id,
                "memory_review",
                f"Memory review: {memory_review['decision']} ({memory_review['reason']}).",
                {
                    "decision": memory_review["decision"],
                    "reason": memory_review["reason"],
                    "selected_memory_id": (memory_review["selected"] or {}).get("id"),
                    "conflict_count": len(memory_review["conflicts"]),
                },
            )
            if self._memory_enabled() and memory_review["selected"]:
                evidence, previous_hash = self._memory_evidence(
                    incident, run_id, memory_review["selected"], previous_hash
                )
                self._event(
                    incident,
                    run_id,
                    "evidence",
                    "Approved memory selected",
                    {
                        "evidence_id": evidence["id"],
                        "memory_id": memory_review["selected"]["id"],
                    },
                )
            self.sleeper(0.08)

            self._update_run(run_id, current_step="synthesis")
            synthesis_inputs = self._synthesis_inputs(observations, memory_review)
            citation_sources = sources_from_evidence(synthesis_inputs, runbooks)
            synthesis = self.provider.synthesize(incident, synthesis_inputs, runbooks)
            diagnosis, confidence = synthesis.diagnosis, synthesis.confidence
            citation_report = validate_citations(synthesis.citations, citation_sources)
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

            reason = None
            if not accepted_citations:
                reason = "Diagnosis has no accepted citation. Collect supporting evidence before proposing an action."
            elif self._abstention_enabled():
                reason = abstention_reason(
                    synthesis,
                    confidence_floor=float(
                        getattr(self.settings, "abstention_confidence_floor", 0.45)
                    ),
                )
            if reason:
                detail = getattr(synthesis, "abstention_detail", None)
                self._event(
                    incident,
                    run_id,
                    "abstention",
                    "Investigation stopped without proposing an action because the evidence was insufficient.",
                    {
                        "reason": reason,
                        **({"detail": detail} if detail else {}),
                        "confidence": confidence,
                        "policy": "abstain" if accepted_citations else "citation_gate",
                    },
                )
                self._update_run(
                    run_id,
                    status="ABSTAINED",
                    current_step="policy_gate",
                    diagnosis=diagnosis,
                    confidence=confidence,
                    finished_at=utc_now(),
                )
                self._update_incident(incident["id"], run_id=run_id, status="ABSTAINED")
                self._ensure_lease(run_id)
                self.decision_logger.close_for_run(
                    run_id,
                    reward=0.0,
                    outcome={
                        "phase": "abstention",
                        "status": "ABSTAINED",
                        "terminal": True,
                        "reason": reason,
                        "diagnosis_confidence": confidence,
                    },
                )
                return

            self._update_run(run_id, current_step="policy_gate")
            service = incident["service"]
            version = correlated_rollout_version(service, observations)
            if version:
                kind = "pause_rollout"
                label = f"Review pausing rollout {version}"
                description = (
                    f"Review pausing rollout {version} for {service}. Confirm it is still in progress "
                    "and compare affected instances with the previous version before approving."
                )
            else:
                kind = "schedule_followup"
                label = "Schedule a follow-up check"
                target = service if service.strip() and service.strip().casefold() != "unknown" else "the candidate services"
                description = f"Ask the on-call owner to check telemetry for {target} during the alert window against the reported symptoms."
            action = {
                "id": f"action-{run_id}-policy", "incident_id": incident["id"],
                "run_id": run_id, "label": label, "description": description,
                "risk": KIND_SPECS[kind]["risk"],
                "created_at": utc_now(),
                "kind": kind,
            }
            self.db.publish_approval_proposal(
                action, diagnosis=diagnosis, confidence=confidence, decision_id=decision["id"],
                lease=_LEASE_CONTEXT.get(),
                outcome={
                    "phase": "investigation",
                    "status": "AWAITING_APPROVAL",
                    "terminal": False,
                    "observation_count": len(observations),
                    "diagnosis_confidence": confidence,
                },
            )
        except StaleExecution:
            return
        except Exception as exc:  # pragma: no cover - defensive worker boundary
            if self._lease_is_current(run_id):
                self.db.update_run(run_id, status="FAILED", current_step="failed", error=str(exc), finished_at=utc_now())
                self._event(incident, run_id, "error", "Investigation failed before completion.", {"error": str(exc)})
        finally:
            _LEASE_CONTEXT.reset(lease_context)

    def run_with_lease(self, run_id: str, worker_id: str, lease_token: str) -> None:
        """Run a queue job while fencing timeline, evidence, and run writes."""

        self.run(run_id, worker_id=worker_id, lease_token=lease_token)

    def _memory_evidence(
        self,
        incident: dict[str, Any],
        run_id: str,
        memory: dict[str, Any],
        previous_hash: str,
    ) -> tuple[dict[str, Any], str]:
        """Record the approved memory as evidence so a citation can be checked.

        Without this the model could name a memory that never entered the hash chain,
        and the review projection would have no row to attribute the claim to.
        """

        return self._evidence(
            incident,
            run_id,
            str(memory["id"]),
            str(memory.get("content", "")),
            f"approved memory ({memory.get('status', 'active')}) selected by the safety gate",
            float(memory.get("confidence", 0.0) or 0.0),
            previous_hash,
            {"connector": "memory-store", "access": "read-only", "source_type": "memory"},
        )

    def _lease_is_current(self, run_id: str) -> bool:
        lease = _LEASE_CONTEXT.get()
        if lease is None:
            return True
        return self.db.queue_lease_matches(run_id, lease[0], lease[1])

    def _ensure_lease(self, run_id: str) -> None:
        if not self._lease_is_current(run_id):
            raise StaleExecution(run_id)

    def _update_run(self, run_id: str, **fields: Any) -> None:
        self._ensure_lease(run_id)
        self.db.update_run(run_id, **fields)

    def _update_incident(self, incident_id: str, *, run_id: str, status: str) -> None:
        self._ensure_lease(run_id)
        self.db.update_incident(incident_id, status=status)

    def _memory_enabled(self) -> bool:
        return bool(getattr(self.settings, "memory_in_diagnosis", False))

    def _abstention_enabled(self) -> bool:
        return str(getattr(self.settings, "abstention_policy", "") or "").strip().lower() == "abstain"

    def _synthesis_inputs(
        self,
        observations: list[Any],
        memory_review: dict[str, Any],
    ) -> list[Any]:
        """Observations plus, when enabled, the memory the safety gate approved.

        G-13 is passed, but this stays behind ``SIGNALDESK_MEMORY_IN_DIAGNOSIS``: the
        measured configuration pairs memory with the abstention prompt, and that prompt
        changes the wording of every diagnosis on a case mix this project has not
        evaluated. Off by default means no behaviour change for anyone who has not
        opted in — including no extra evidence row, because a memory that never reached
        the model must not appear in the evidence chain as if it had.
        """

        if not self._memory_enabled():
            return list(observations)
        selected = memory_review.get("selected")
        if not selected:
            return list(observations)
        context = {
            "source": str(selected["id"]),
            "source_type": "memory",
            "claim": str(selected.get("content", "")),
            "detail": "approved memory selected by the safety gate",
            "confidence": float(selected.get("confidence", 0.0) or 0.0),
        }
        return [*observations, context]

    def _event(self, incident: dict[str, Any], run_id: str, kind: str, message: str, metadata: dict[str, Any] | None = None) -> None:
        self._ensure_lease(run_id)
        self.db.add_timeline(incident["id"], kind, message, metadata, run_id)

    def _evidence(self, incident: dict[str, Any], run_id: str, source: str, claim: str, detail: str, confidence: float, previous_hash: str, metadata: dict[str, Any] | None = None) -> tuple[dict[str, Any], str]:
        self._ensure_lease(run_id)
        created_at = utc_now()
        payload = {"incident_id": incident["id"], "run_id": run_id, "source": source, "claim": claim, "detail": detail, "confidence": confidence, "previous_hash": previous_hash, "created_at": created_at}
        if metadata:
            payload["metadata"] = dict(metadata)
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        evidence = self.db.add_evidence({**payload, "hash": digest})
        return evidence, digest

