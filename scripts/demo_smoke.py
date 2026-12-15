"""Run the complete offline demo contract without contacting external systems.

This is a small acceptance probe for the local demo. It starts the FastAPI app against an
isolated SQLite database, waits for the in-process investigation thread, checks the evidence
and postmortem endpoints, then exercises both action branches:

* ``inc-001`` is high risk and must remain deferred after one local approval;
* ``inc-002`` is low risk and completes in the selected simulate/sandbox/canary mode.

Usage::

    .venv-lg\\Scripts\\python.exe scripts/demo_smoke.py
    .venv-lg\\Scripts\\python.exe scripts/demo_smoke.py --mode sandbox --keep-db

The script deliberately forces the offline demo settings so a developer shell with deployment
variables cannot accidentally make a network call or write to a shared database.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _wait_for(
    check: Callable[[], Any], *, timeout_seconds: float = 8.0, interval_seconds: float = 0.05
) -> Any:
    deadline = time.monotonic() + timeout_seconds
    last: Any = None
    while time.monotonic() < deadline:
        last = check()
        if last:
            return last
        time.sleep(interval_seconds)
    raise RuntimeError(f"demo did not reach the expected state within {timeout_seconds}s: {last!r}")


def _incident(client: Any, incident_id: str) -> dict[str, Any]:
    response = client.get(f"/api/incidents/{incident_id}")
    response.raise_for_status()
    return response.json()


def configure_demo(mode: str, db_path: Path, *, seed_demo: bool = True) -> None:
    os.environ.update(
        {
            "SIGNALDESK_DB_PATH": str(db_path),
            "SIGNALDESK_ACTION_EXECUTION": mode,
            "SIGNALDESK_DISPATCH": "thread",
            "SIGNALDESK_SEED_DEMO": "1" if seed_demo else "0",
            "SIGNALDESK_AUTH_REQUIRED": "0",
            "SIGNALDESK_RATE_LIMIT": "0",
            "SIGNALDESK_WORKFLOW_BACKEND": "inprocess",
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


def run(mode: str, db_path: Path) -> dict[str, Any]:
    configure_demo(mode, db_path)
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        health = client.get("/api/health")
        health.raise_for_status()
        demo = client.get("/api/demo")
        demo.raise_for_status()
        if {item["id"] for item in demo.json()["incidents"]} < {"inc-001", "inc-002"}:
            raise RuntimeError("demo seed is incomplete")

        # The notification-api action is intentionally high risk: one local operator must not
        # be able to turn a single click into an executable action.
        started_high = client.post("/api/incidents/inc-001/investigate")
        started_high.raise_for_status()
        high = _wait_for(
            lambda: (
                item
                if (item := _incident(client, "inc-001")).get("runs")
                and item["runs"][0].get("status") == "AWAITING_APPROVAL"
                else None
            )
        )
        high_action = high["actions"][0]
        deferred = client.post(f"/api/actions/{high_action['id']}/approve")
        deferred.raise_for_status()
        deferred_body = deferred.json()
        if deferred_body.get("execution") is not None or "deferred" not in deferred_body:
            raise RuntimeError("high-risk action unexpectedly executed after one approval")

        # The search-index fixture uses a low-risk follow-up action, so it demonstrates the
        # complete approved -> simulated execution path without requiring a second identity.
        started_low = client.post("/api/incidents/inc-002/investigate")
        started_low.raise_for_status()
        low = _wait_for(
            lambda: (
                item
                if (item := _incident(client, "inc-002")).get("runs")
                and item["runs"][0].get("status") == "AWAITING_APPROVAL"
                else None
            )
        )
        low_action = low["actions"][0]
        executed = client.post(f"/api/actions/{low_action['id']}/approve")
        executed.raise_for_status()
        executed_body = executed.json()
        execution = executed_body.get("execution") or {}
        expected_executor = "simulated" if mode == "simulate" else mode
        if executed_body.get("status") != "EXECUTED" or execution.get("executor") != expected_executor:
            raise RuntimeError(f"low-risk action did not execute in {mode} mode: {executed_body!r}")

        verified = client.get("/api/incidents/inc-002/evidence/verify")
        verified.raise_for_status()
        verification = verified.json()
        if not verification.get("valid"):
            raise RuntimeError(f"evidence chain verification failed: {verification!r}")

        postmortem = client.get("/api/incidents/inc-002/postmortem")
        postmortem.raise_for_status()
        report = postmortem.json()
        if not report.get("verification", {}).get("ok"):
            raise RuntimeError(f"postmortem verification failed: {report!r}")

    return {
        "mode": mode,
        "database": str(db_path),
        "health": health.json().get("status"),
        "high_risk": {"status": deferred_body.get("status"), "deferred": deferred_body.get("deferred")},
        "low_risk": {"status": executed_body.get("status"), "executor": execution.get("executor")},
        "evidence_chain_valid": verification.get("valid"),
        "postmortem_verified": report.get("verification", {}).get("ok"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the isolated SignalDesk offline demo smoke")
    parser.add_argument("--mode", choices=("simulate", "sandbox", "canary"), default="simulate")
    parser.add_argument("--db", type=Path, help="SQLite path; defaults to a temporary file")
    parser.add_argument("--keep-db", action="store_true", help="keep the temporary database after the run")
    args = parser.parse_args(argv)

    temporary_dir: Path | None = None
    if args.db:
        db_path = args.db.resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        temporary_dir = Path(tempfile.mkdtemp(prefix="signaldsk-demo-"))
        db_path = temporary_dir / "demo.db"

    try:
        print(json.dumps(run(args.mode, db_path), indent=2, sort_keys=True))
    finally:
        if temporary_dir is not None and args.keep_db:
            print(f"temporary database kept at {db_path}")
        elif temporary_dir is not None:
            # SQLite may still have a short-lived Windows handle after TestClient exits. The
            # cleanup is best-effort; the smoke result itself must not be masked by housekeeping.
            shutil.rmtree(temporary_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
