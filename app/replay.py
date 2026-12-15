"""Build a deterministic, read-only replay artifact for one investigation run.

The artifact is a snapshot of rows already persisted by the investigation. It gives
offline evaluators and future policy experiments the exact incident context, evidence,
timeline, actions, and observation decisions without calling a model or connector.
"""

from __future__ import annotations

import hashlib
import json
from sys import float_info
from typing import Any

from . import action_executor
from .db import Database
from .decision_log import state_hash


def build(db: Database, *, run_id: str) -> dict[str, Any]:
    artifact = {"artifact_version": "replay.v1", **db.read_run_replay(run_id)}
    for decision in artifact["policy_decisions"]:
        decision["state_hash_valid"] = state_hash(decision["state_json"]) == decision["state_hash"]
    artifact["artifact_hash"] = fingerprint(artifact)
    artifact["verification"] = verify(artifact)
    return artifact


def fingerprint(artifact: dict[str, Any]) -> str:
    """Return a stable digest for the persisted replay payload.

    Verification metadata is excluded so checking an artifact does not change the value it
    authenticates. The digest is an integrity check for exported snapshots, not a signature
    and not proof that a diagnosis is causally correct.
    """

    payload = {
        key: value
        for key, value in artifact.items()
        if key not in {"artifact_hash", "verification"}
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def verify(artifact: dict[str, Any]) -> dict[str, Any]:
    """Check structural replay invariants without accessing external systems."""

    run = artifact.get("run") or {}
    incident = artifact.get("incident") or {}
    run_id = run.get("id")
    incident_id = incident.get("id")
    problems: list[str] = []
    if not run_id:
        problems.append("missing run.id")
    if not incident_id:
        problems.append("missing incident.id")
    if run.get("incident_id") != incident_id:
        problems.append("run incident_id does not match incident.id")
    expected_hash = artifact.get("artifact_hash")
    if not expected_hash:
        problems.append("missing artifact_hash")
    elif expected_hash != fingerprint(artifact):
        problems.append("artifact_hash does not match the replay payload")
    if not (artifact.get("evidence_chain") or {}).get("valid", False):
        problems.append("evidence chain is not valid")

    for item in artifact.get("timeline", []):
        if item.get("incident_id") != incident_id:
            problems.append(f"timeline row {item.get('id')} belongs to another incident")
        if item.get("run_id") not in {None, run_id}:
            problems.append(f"timeline row {item.get('id')} belongs to another run")
    for item in artifact.get("evidence", []):
        if item.get("incident_id") != incident_id:
            problems.append(f"evidence row {item.get('id')} belongs to another incident")
        if item.get("run_id") not in {None, run_id}:
            problems.append(f"evidence row {item.get('id')} belongs to another run")
    for action in artifact.get("actions", []):
        if action.get("incident_id") != incident_id or action.get("run_id") not in {None, run_id}:
            problems.append(f"action {action.get('id')} has the wrong owner")
    for item in artifact.get("policy_decisions", []):
        if item.get("incident_id") != incident_id or item.get("run_id") != run_id:
            problems.append(f"policy decision {item.get('id')} has the wrong owner")
        if item.get("state_hash_valid") is not True:
            problems.append(f"policy decision {item.get('id')} has an invalid state hash")
    return {"ok": not problems, "problems": problems}

def _finite_number(value: Any) -> bool:
    return type(value) in (int, float) and -float_info.max <= value <= float_info.max


def _measured_candidates(row: dict[str, Any], scores: dict[str, Any]) -> list[dict[str, Any]]:
    measured = [
        (name, reading) for name, reading in scores.items() if name.strip()
        and isinstance(reading, dict)
        and _finite_number(reading.get("score")) and reading["score"] > 0
    ]
    measured.sort(key=lambda item: (-item[1]["score"], item[0]))
    return [
        {
            "service": name, "metric": reading.get("metric"), "evidence_id": row["id"],
            **{key: reading[key] for key in ("reference", "observed", "score")
               if _finite_number(reading.get(key))},
        }
        for name, reading in measured[:2]
    ]


def _observed_candidates(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep candidates from one observation window with their original evidence ID."""
    for row in reversed(evidence):
        metadata = row.get("metadata") or {}
        explicit = metadata.get("candidate_services")
        if isinstance(explicit, list):
            return [
                {"service": item["service"], "metric": item.get("metric"), "evidence_id": row["id"]}
                for item in explicit if isinstance(item, dict)
                and isinstance(item.get("service"), str) and item["service"].strip()
            ]
        scores = metadata.get("scores")
        if row["source"].startswith("metrics:") and isinstance(scores, dict):
            return _measured_candidates(row, scores)
    return []


def _valid_measurement(value: Any) -> bool:
    return _finite_number(value) and value >= 0


def _outcome_followup(
    basis: dict[str, Any], subsequent: list[dict[str, Any]], services: set[str]
) -> dict[str, Any]:
    metadata = basis["metadata"]
    for row in subsequent:
        detail = row.get("metadata") or {}
        same_window = detail.get("window") == metadata["window"] and detail.get("connector") == metadata.get("connector")
        if row["source"] == basis["source"] and same_window:
            break
        if (
            row["source"] != "metrics:followup"
            or detail.get("check") != "outcome_context"
            or detail.get("basis_source") != basis["source"]
            or not same_window
            or detail.get("access") not in (None, "read-only")
        ):
            continue
        readings = []
        raw_readings = detail.get("readings")
        if isinstance(raw_readings, list):
            for reading in raw_readings:
                if (
                    not isinstance(reading, dict)
                    or not isinstance(reading.get("service"), str)
                    or reading["service"] not in services
                    or not isinstance(reading.get("metric"), str)
                    or not reading["metric"].strip()
                    or not _valid_measurement(reading.get("reference"))
                    or not _valid_measurement(reading.get("observed"))
                ):
                    continue
                projected = {key: reading[key] for key in ("service", "metric", "reference", "observed")}
                if isinstance(reading.get("unit"), str) and reading["unit"].strip():
                    projected["unit"] = reading["unit"]
                readings.append(projected)
        raw_missing = detail.get("missing")
        missing = (
            [value for value in raw_missing if isinstance(value, str) and value.strip()]
            if isinstance(raw_missing, list) else []
        )
        if not readings and not missing:
            missing = ["Same-window request and failure measurements"]
        return {
            "status": "recorded" if readings else "unavailable",
            "evidence_id": row["id"],
            "readings": readings,
            "missing": missing,
        }
    return {
        "status": "not_run",
        "readings": [],
        "missing": ["Same-window request and failure measurements"],
    }


def _direction_review(
    evidence: list[dict[str, Any]], *, run_id: str, incident_id: str
) -> dict[str, Any] | None:
    run_rows = [row for row in evidence if row["run_id"] == run_id and row["incident_id"] == incident_id]
    for index, row in enumerate(run_rows):
        metadata = row.get("metadata") or {}
        if (
            row["source"] != "metrics:early"
            or metadata.get("direction_review") is not True
            or metadata.get("window") != "early"
            or metadata.get("access") not in (None, "read-only")
        ):
            continue
        scores = metadata.get("scores")
        candidates = _measured_candidates(row, scores) if isinstance(scores, dict) else []
        if not candidates:
            return None
        leading = candidates[0]
        service, metric = leading["service"], leading["metric"]
        reference, observed = leading.get("reference"), leading.get("observed")
        if (
            metric not in (f"{service}_latency-50", f"{service}_latency-90")
            or not _valid_measurement(reference)
            or not _valid_measurement(observed)
        ):
            return None
        if observed < reference:
            direction = "decreased"
            interpretation = (
                "The recorded latency percentile fell. Service recovery and the source of the incident remain unconfirmed."
            )
            competing = (
                "A change in which requests reached the service, including requests failing before completion, "
                "can also lower the latency percentile."
            )
        elif observed > reference:
            direction = "increased"
            interpretation = "The recorded latency percentile rose. The source of the slowdown remains unconfirmed."
            competing = "A change in the request mix or time spent waiting on a dependency can also raise the latency percentile."
        else:
            direction = "unchanged"
            interpretation = (
                "The recorded latency percentile held steady. "
                "Request outcomes and the source of the incident remain unconfirmed."
            )
            competing = "Request failures or changes in the request mix can occur while the reported percentile holds steady."
        followup = _outcome_followup(row, run_rows[index + 1:], {candidate["service"] for candidate in candidates})
        names = " and ".join(candidate["service"] for candidate in candidates)
        has_leading_error_metric = any(
            reading["service"] == service and reading["metric"] == f"{service}_error"
            for reading in followup["readings"]
        )
        if has_leading_error_metric:
            next_step = (
                f"Inspect one request trace through {service} in the alert window "
                "to locate the first failing or slow span."
            )
        else:
            next_step = (
                f"Compare total and failed ingress request counts for {names} across the "
                "reference and alert windows to check whether the share of failed requests changed."
            )
        return {
            "service": service,
            "metric": metric,
            "reference": reference,
            "observed": observed,
            "direction": direction,
            "evidence_id": row["id"],
            "interpretation": interpretation,
            "competing_explanation": competing,
            "followup": followup,
            "next_step": next_step,
        }
    return None


def _handoff_next_step(status: str, candidates: list[dict[str, Any]], actions: list[dict[str, Any]]) -> str:
    if status in {"QUEUED", "RUNNING"}:
        return "Follow the run timeline for the next investigation step."
    if status == "FAILED":
        return "Inspect the last worker error in this run's timeline before retrying."
    if status == "ABSTAINED":
        if len(candidates) >= 2:
            first, second = candidates[:2]
            return (
                f"Compare spans for the same requests through {first['service']} and "
                f"{second['service']} in the alert window. Check where latency first rises "
                "and whether the logs show matching errors."
            )
        if candidates:
            return f"Check dependency traces and error logs for {candidates[0]['service']} in the alert window."
        return "Collect service metrics and error logs for the alert window, then reassess the diagnosis."
    for action in actions:
        if action["status"] in {"PENDING", "APPROVED"} and not action["execution_status"]:
            if action["approvals_required"] is None:
                return "Review the proposed action and confirm its approval policy."
            if action["approvals_received"] < action["approvals_required"]:
                return f"Review the evidence for '{action['label']}' and the outstanding approvals."
            return f"Check the execution record for '{action['label']}' before treating it as applied."
    if any(action["execution_status"] for action in actions):
        return "Review the recorded executor and outcome, then verify service health against the alert window."
    if actions and all(action["status"] == "REJECTED" for action in actions):
        return "Review the rejected proposal and collect fresh evidence before proposing another action."
    return "Review this run's evidence and verify the current service symptoms."


def handoff(db: Database, artifact: dict[str, Any], *, approval_ttl_seconds: int) -> dict[str, Any]:
    """Project a verified replay into shift handoff facts and a separate suggested check."""
    run, incident = artifact["run"], artifact["incident"]
    observed = [row for row in artifact["evidence"] if row["source"] != "synthesis"]
    evidence = [
        {**{key: row[key] for key in ("id", "source", "claim", "detail")},
         "connector": (row.get("metadata") or {}).get("connector")}
        for row in observed
    ]
    candidates = _observed_candidates(observed)
    abstention = next((event for event in reversed(artifact["timeline"]) if event["kind"] == "abstention"), None)
    reason = None
    if abstention:
        reason = abstention["metadata"].get("reason") or abstention["message"]
        detail = abstention["metadata"].get("detail")
        if detail and detail != reason:
            reason = f"{detail} {reason}"
    actions = []
    for row in artifact["actions"]:
        gate = action_executor.executability(db, row, ttl_seconds=approval_ttl_seconds)
        execution = gate.get("execution") or {}
        actions.append({
            **{key: row.get(key) for key in ("id", "label", "kind", "status")},
            "risk": gate.get("risk") or row.get("risk"),
            "approvals_required": gate["required"],
            "approvals_received": gate["approvals"] if gate["required"] is not None else None,
            "execution_status": execution.get("state"),
            "executor": execution.get("executor"),
        })
    direction_review = _direction_review(observed, run_id=run["id"], incident_id=incident["id"])
    next_step = _handoff_next_step(run["status"], candidates, actions)
    if direction_review and run["status"] == "ABSTAINED":
        next_step = direction_review["next_step"]
    return {
        "run_id": run["id"], "incident_id": incident["id"],
        "service": incident.get("service"), "title": incident.get("title"),
        "status": run["status"], "current_step": run.get("current_step"),
        "diagnosis": None if run["status"] == "ABSTAINED" or abstention else run.get("diagnosis"),
        "abstention_reason": reason, "evidence": evidence, "candidates": candidates,
        "actions": actions, "next_step": next_step,
        **({"direction_review": direction_review} if direction_review else {}),
    }
