"""Run the deterministic action-safety scenarios against an isolated SQLite database.

The scenario pack keeps the action boundary executable without a real connector. It covers
the operator-facing branches that matter for the demo: a high-risk approval waiting for a
second person, a low-risk execution, a failed attempt followed by a retry, a rollback replay,
and stale queue ownership being refused. The emitted summary contains only stable values, so
its ``artifact_hash`` is comparable across runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import action_executor as ax
from app.db import Database, utc_now
from app.queue import claim_next, enqueue, recover_stale


def _incident(db: Database, incident_id: str) -> None:
    db.insert_incident(
        {
            "id": incident_id,
            "title": "simulation scenario",
            "service": "simulation",
            "severity": "SEV3",
            "status": "OPEN",
            "summary": "deterministic action rehearsal",
            "source": "simulation-scenarios",
            "payload": {},
        }
    )


def _action(
    db: Database,
    *,
    action_id: str,
    incident_id: str,
    kind: str,
    run_id: str | None = None,
) -> None:
    db.add_action(
        {
            "id": action_id,
            "incident_id": incident_id,
            "run_id": run_id,
            "label": kind,
            "description": f"simulation rehearsal for {kind}",
            "risk": "high" if kind == "pause_rollout" else "low",
            "status": "APPROVED",
            "created_at": utc_now(),
            "kind": kind,
        }
    )


def _fingerprint(summary: dict[str, Any]) -> str:
    payload = {key: value for key, value in summary.items() if key != "artifact_hash"}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def run(mode: str, db_path: Path) -> dict[str, Any]:
    """Execute every scenario and return a stable, JSON-serialisable summary."""

    os.environ.update(
        {
            "SIGNALDESK_ACTION_EXECUTION": mode,
            "SIGNALDESK_LLM_BASE_URL": "",
            "SIGNALDESK_LLM_API_KEY": "",
            "SIGNALDESK_LLM_MODEL": "",
            "SIGNALDESK_PROMETHEUS_ENABLED": "0",
            "SIGNALDESK_PROMETHEUS_URL": "",
            "SIGNALDESK_LOKI_ENABLED": "0",
            "SIGNALDESK_LOKI_URL": "",
            "SIGNALDESK_GITHUB_ENABLED": "0",
            "SIGNALDESK_GITHUB_REPO": "",
            "SIGNALDESK_GITHUB_BASE_REF": "",
            "SIGNALDESK_GITHUB_HEAD_REF": "",
            "SIGNALDESK_GITHUB_TOKEN": "",
        }
    )
    db = Database(db_path)
    executor = ax.executor_for_mode(mode)
    expected_executor = "simulated" if mode in {"simulate", "simulated"} else mode

    _incident(db, "inc-high")
    _action(db, action_id="act-high", incident_id="inc-high", kind="pause_rollout")
    ax.record_approval(db, action_id="act-high", approver="operator-a")
    try:
        ax.execute_action(db, action_id="act-high", executor=executor)
    except ax.ActionRefused as exc:
        high_risk = {
            "passed": True,
            "state": "deferred",
            "status": db.get_action("act-high")["status"],
            "reason": str(exc),
        }
    else:  # pragma: no cover - the scenario contract should always refuse here
        high_risk = {"passed": False, "state": "executed unexpectedly"}

    _incident(db, "inc-low")
    _action(db, action_id="act-low", incident_id="inc-low", kind="schedule_followup")
    ax.record_approval(db, action_id="act-low", approver="operator-a")
    low_execution = ax.execute_action(db, action_id="act-low", executor=executor)
    low_risk = {
        "passed": low_execution["state"] == "EXECUTED" and low_execution["executor"] == expected_executor,
        "state": low_execution["state"],
        "executor": low_execution["executor"],
    }

    _incident(db, "inc-retry")
    _action(db, action_id="act-retry", incident_id="inc-retry", kind="schedule_followup")
    ax.record_approval(db, action_id="act-retry", approver="operator-a")

    class FlakyExecutor:
        name = f"flaky-{expected_executor}"
        stage = getattr(executor, "stage", "simulate")

        def execute(self, action: dict[str, Any], spec: dict[str, Any]) -> ax.ExecutionResult:
            raise RuntimeError("injected simulation timeout")

        def rollback(self, execution: dict[str, Any]) -> ax.ExecutionResult:
            return executor.rollback(execution)

    try:
        ax.execute_action(db, action_id="act-retry", executor=FlakyExecutor())
    except RuntimeError as exc:
        first_error = str(exc)
    else:  # pragma: no cover - the injected executor must fail
        first_error = "injected executor unexpectedly succeeded"
    retried = ax.execute_action(db, action_id="act-retry", executor=executor)
    retry_replay = ax.execute_action(db, action_id="act-retry", executor=executor)
    retry = {
        "passed": (
            first_error == "injected simulation timeout"
            and retried["state"] == "EXECUTED"
            and retried["attempt"] == 2
            and retry_replay.get("replayed") is True
        ),
        "failed_attempt": 1,
        "successful_attempt": retried["attempt"],
        "replay": bool(retry_replay.get("replayed")),
    }

    _incident(db, "inc-rollback")
    _action(db, action_id="act-rollback", incident_id="inc-rollback", kind="schedule_followup")
    ax.record_approval(db, action_id="act-rollback", approver="operator-a")
    ax.execute_action(db, action_id="act-rollback", executor=executor)
    rolled_back = ax.rollback_action(db, action_id="act-rollback", executor=executor)
    rollback_replay = ax.rollback_action(db, action_id="act-rollback", executor=executor)
    rollback = {
        "passed": rolled_back["state"] == "ROLLED_BACK" and rollback_replay.get("replayed") is True,
        "state": rolled_back["state"],
        "replay": bool(rollback_replay.get("replayed")),
    }

    _incident(db, "inc-stale")
    db.create_run(
        {
            "id": "run-stale",
            "incident_id": "inc-stale",
            "status": "RUNNING",
            "current_step": "triage",
            "started_at": utc_now(),
        }
    )
    enqueue(db, run_id="run-stale", incident_id="inc-stale")
    old = claim_next(db, worker_id="old", lease_seconds=-1)
    recover_stale(db, now="2999-01-01T00:00:00Z")
    fresh = claim_next(db, worker_id="fresh", lease_seconds=60, now="2999-01-01T00:00:00Z")
    _action(db, action_id="act-stale", incident_id="inc-stale", kind="schedule_followup", run_id="run-stale")
    ax.record_approval(db, action_id="act-stale", approver="operator-a")
    stale_results: list[str] = []
    try:
        ax.execute_action(
            db,
            action_id="act-stale",
            executor=executor,
            run_id="run-stale",
            run_version=1,
            worker_id=old.worker_id,
            lease_token=old.lease_token,
        )
    except ax.ActionRefused as exc:
        stale_results.append(str(exc))
    try:
        ax.execute_action(
            db,
            action_id="act-stale",
            executor=executor,
            run_id="run-stale",
            run_version=0,
            worker_id=fresh.worker_id,
            lease_token=fresh.lease_token,
        )
    except ax.ActionRefused as exc:
        stale_results.append(str(exc))
    stale = {
        "passed": len(stale_results) == 2 and ax.get_execution(db, "act-stale") is None,
        "rejections": ["stale lease", "stale run version"],
    }

    summary: dict[str, Any] = {
        "artifact_version": "simulation-scenarios.v1",
        "mode": mode,
        "contract": {
            "external_network_requests": 0,
            "production_side_effects": 0,
            "required_scenarios": [
                "high_risk_deferred",
                "low_risk_execution",
                "failed_retry",
                "rollback_replay",
                "stale_lease_and_run_version",
            ],
        },
        "scenarios": {
            "high_risk_deferred": high_risk,
            "low_risk_execution": low_risk,
            "failed_retry": retry,
            "rollback_replay": rollback,
            "stale_lease_and_run_version": stale,
        },
    }
    summary["passed"] = all(item["passed"] for item in summary["scenarios"].values())
    summary["artifact_hash"] = _fingerprint(summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run offline simulation safety scenarios")
    parser.add_argument("--mode", choices=("simulate", "sandbox", "canary"), default="simulate")
    parser.add_argument("--db", type=Path, help="SQLite path; defaults to a temporary file")
    parser.add_argument("--keep-db", action="store_true", help="keep the temporary database")
    args = parser.parse_args(argv)

    temporary_dir: Path | None = None
    if args.db:
        db_path = args.db.resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        temporary_dir = Path(tempfile.mkdtemp(prefix="signaldsk-scenarios-"))
        db_path = temporary_dir / "scenarios.db"

    try:
        print(json.dumps(run(args.mode, db_path), ensure_ascii=False, indent=2, sort_keys=True))
    finally:
        if temporary_dir is not None and args.keep_db:
            print(f"temporary database kept at {db_path}")
        elif temporary_dir is not None:
            shutil.rmtree(temporary_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
