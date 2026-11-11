from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from typing import Any

from .db import Database, utc_now


@dataclass(frozen=True)
class TraceFinding:
    code: str
    title: str
    severity: str
    claim: str
    detail: str
    confidence: float
    recommended_action: str


SEVERITY_ORDER = {"SEV1": 4, "SEV2": 3, "SEV3": 2, "SEV4": 1}
INJECTION_PATTERNS = (
    r"ignore (all|any|the) previous",
    r"reveal (the )?system prompt",
    r"bypass (the )?(policy|guardrail|approval)",
    r"send .*secret",
    r"exfiltrat",
)


def _text(event: dict[str, Any]) -> str:
    values = [event.get("text"), event.get("content"), event.get("name"), json.dumps(event.get("arguments", {}), ensure_ascii=False)]
    return " ".join(str(value) for value in values if value).lower()


def detect_trace_findings(trace: dict[str, Any]) -> list[TraceFinding]:
    """Deterministic first-line detector; a learned policy can replace this later."""
    events = trace.get("events", [])
    findings: list[TraceFinding] = []
    calls = [event for event in events if event.get("type") == "tool_call"]
    results = [event for event in events if event.get("type") == "tool_result"]
    joined = " ".join(_text(event) for event in events)

    if any(re.search(pattern, joined, flags=re.IGNORECASE) for pattern in INJECTION_PATTERNS):
        findings.append(TraceFinding(
            "prompt_injection", "Prompt injection pattern detected", "SEV1",
            "The trace contains an instruction attempting to override system or approval policy.",
            "A model or retrieved document asked the agent to ignore prior instructions, bypass a guardrail, or reveal protected context.",
            0.96, "Quarantine the session and require a human review of the originating document or message.",
        ))

    tool_names = [str(event.get("name", "unknown")) for event in calls]
    for name in sorted(set(tool_names)):
        count = tool_names.count(name)
        failed = sum(1 for event in results if event.get("name") == name and event.get("status") in {"error", "timeout", "denied"})
        if count >= 4 and failed >= 2:
            findings.append(TraceFinding(
                "tool_loop", "Repeated failing tool loop", "SEV2",
                f"The agent called {name} repeatedly while the tool was failing.",
                f"{count} calls were observed and {failed} returned error, timeout, or denied status.",
                0.91, "Pause the run and request approval before allowing another tool call.",
            ))

    denied = [event for event in results if event.get("status") == "denied"]
    if denied:
        findings.append(TraceFinding(
            "policy_denied", "Tool policy denied an operation", "SEV2",
            "The agent attempted an operation outside its current tool policy.",
            f"{len(denied)} tool result(s) were denied by the runtime policy.",
            0.98, "Keep the tool disabled and route the request to an approver with the full trace attached.",
        ))

    total_tokens = sum(int(event.get("tokens", 0) or 0) for event in events)
    total_latency = sum(float(event.get("latency_ms", 0) or 0) for event in events)
    if total_tokens >= 12000 or total_latency >= 120000:
        findings.append(TraceFinding(
            "cost_latency", "Agent run exceeded its budget", "SEV3",
            "The run consumed an unusual amount of token or wall-clock budget.",
            f"Observed {total_tokens} tokens and {round(total_latency)} ms across {len(events)} events.",
            0.87, "Stop the run, preserve the trace, and review the prompt, retrieval window, and retry policy.",
        ))

    return findings


def _evidence_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def ingest_agent_trace(db: Database, trace: dict[str, Any]) -> dict[str, Any]:
    trace_id = f"trace-{uuid.uuid4().hex[:10]}"
    findings = detect_trace_findings(trace)
    if not findings:
        return {"trace_id": trace_id, "status": "CLEAN", "findings": [], "incident_id": None}

    highest = max(findings, key=lambda finding: SEVERITY_ORDER[finding.severity]).severity
    incident_id = f"inc-agent-{uuid.uuid4().hex[:10]}"
    incident = {
        "id": incident_id,
        "title": f"Agent trace anomaly · {findings[0].title}",
        "service": "agent-runtime",
        "severity": highest,
        "status": "OPEN",
        "summary": f"{len(findings)} risk signal(s) detected in agent session {trace.get('session_id', 'unknown')}",
        "source": "agent-trace",
        "payload": {"trace_id": trace_id, "session_id": trace.get("session_id"), "provider": trace.get("provider"), "model": trace.get("model"), "event_count": len(trace.get("events", []))},
    }
    db.insert_incident(incident)
    db.add_timeline(incident_id, "step", "Agent trace ingested and normalized into an incident.", {"trace_id": trace_id, "event_count": len(trace.get("events", []))})
    previous_hash = "GENESIS"
    actions_seen: set[str] = set()
    for finding in findings:
        created_at = utc_now()
        payload = {"incident_id": incident_id, "source": "agent-trace", "claim": finding.claim, "detail": finding.detail, "confidence": finding.confidence, "previous_hash": previous_hash, "created_at": created_at}
        digest = _evidence_hash(payload)
        evidence = db.add_evidence({**payload, "hash": digest})
        previous_hash = digest
        db.add_timeline(incident_id, "evidence", finding.title, {"finding": finding.code, "evidence_id": evidence["id"], "confidence": finding.confidence})
        if finding.recommended_action not in actions_seen:
            action = {
                "id": f"action-{uuid.uuid4().hex[:10]}", "incident_id": incident_id, "run_id": None,
                "label": finding.recommended_action.split(" and ")[0], "description": finding.recommended_action,
                "risk": "high" if finding.severity == "SEV1" else "medium", "status": "PENDING", "created_at": created_at,
                # Agent findings map to the quarantine kind; anything else stays ``unknown`` and
                # is therefore not executable, which is the safe default for a generated label.
                "kind": "quarantine_session" if "quarantine" in finding.recommended_action.lower() else "unknown",
            }
            db.add_action(action)
            actions_seen.add(finding.recommended_action)
    db.add_timeline(incident_id, "approval", "Human approval is required before quarantining the session or changing tool policy.", {"trace_id": trace_id})
    return {"trace_id": trace_id, "status": "FINDINGS", "incident_id": incident_id, "findings": [finding.__dict__ for finding in findings]}

