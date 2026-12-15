"""Deterministic Loki connector -> investigation -> review replay.

The replay uses ``httpx.MockTransport`` and the deterministic model provider. It
never opens a socket and records the product-facing evidence/review contract.
"""
from __future__ import annotations

import gc
import dataclasses
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

# Allow direct execution (``python experiments/connectors/loki_e2e_replay.py``)
# from the repository root without installing the package.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.evidence_review import EvidenceReviewService
from app.investigator import InvestigationEngine
from app.telemetry import DemoTelemetry, ReadOnlyTelemetry
from app.telemetry_loki import LokiJSONConnector

FIXED_TIME = "2026-01-15T12:00:00+00:00"


def run_replay(db_path: str | Path) -> dict[str, object]:
    """Run one offline connector replay and return stable summary metrics."""
    try:
        from fastapi.testclient import TestClient
        import app.main as main
    except ModuleNotFoundError as exc:
        if exc.name == "fastapi":
            raise RuntimeError("loki replay requires the app dependencies, including fastapi") from exc
        raise

    requests: list[httpx.Request] = []
    streams = [
        {
            "stream": {"service": "notification-api", "level": "error"},
            "values": [
                ["1700000003000000000", "timeout waiting for template-renderer after 2.0s"],
                ["1700000002000000000", "upstream request failed: context deadline exceeded"],
                ["1700000001000000000", "5xx from template-renderer"],
            ],
        },
        {
            "stream": {"service": "notification-api", "level": "warn"},
            "values": [["1700000004000000000", "retry budget nearly exhausted"]],
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"resultType": "streams", "result": streams},
            },
        )

    connector = LokiJSONConnector(
        "http://loki.replay",
        query='{service="notification-api"}',
        limit=100,
        transport=httpx.MockTransport(handler),
        enabled=True,
    )
    telemetry = ReadOnlyTelemetry([DemoTelemetry(), connector])
    db = Database(db_path)
    db.insert_incident({
        "id": "inc-replay",
        "title": "Notification API error storm",
        "service": "notification-api",
        "severity": "SEV2",
        "summary": "5xx rate crossed 15%",
        "status": "OPEN",
        "payload": {"error_rate": 18},
    })
    db.add_runbook({
        "id": "rb-replay",
        "title": "Dependency timeout after rollout",
        "service": "notification-api",
        "version": "v1",
        "status": "active",
        "source_type": "runbook",
        "tags": ["timeout", "5xx", "rollout"],
        "body": "Check dependency latency and pause the latest rollout after approval.",
    })
    run = {"id": "run-replay", "incident_id": "inc-replay", "status": "QUEUED", "current_step": "queued", "started_at": FIXED_TIME}
    db.create_run(run)
    engine = InvestigationEngine(db, telemetry=telemetry, sleeper=lambda _: None)

    # The fixed clock makes evidence hashes reproducible across replay runs.
    with patch("app.investigator.utc_now", return_value=FIXED_TIME):
        engine.run(run["id"])

    evidence = db.list_evidence("inc-replay", "run-replay")
    verification = db.verify_evidence_chain("inc-replay")
    loki_evidence = [item for item in evidence if item["metadata"].get("provider") == "loki"]

    # Exercise the actual GET handler through an ASGI client while retaining a
    # local database. No network transport is involved in this request.
    # ``settings`` is pinned for the duration too: auth is off by default, but a machine
    # with ``SIGNALDESK_AUTH_REQUIRED=1`` exported would make this replay answer 401 and
    # fail for a reason unrelated to the connector contract. A replay describes one fixed
    # configuration rather than inheriting the shell it happens to run in.
    old_db, old_reviews, old_settings = main.db, main.evidence_reviews, main.settings
    main.db = db
    main.evidence_reviews = EvidenceReviewService(db)
    main.settings = dataclasses.replace(old_settings, auth_required=False)
    try:
        with TestClient(main.app) as client:
            response = client.get("/api/incidents/inc-replay/evidence/review", params={"run_id": "run-replay"})
    finally:
        main.db, main.evidence_reviews, main.settings = old_db, old_reviews, old_settings
    response.raise_for_status()
    review = response.json()
    run_after = db.get_run("run-replay")
    actions = db.list_actions("inc-replay")
    metadata_ok = bool(loki_evidence) and all(
        item["metadata"].get("connector") == "loki-http"
        and item["metadata"].get("access") == "read-only"
        and item["metadata"].get("provider") == "loki"
        for item in loki_evidence
    )
    content_hash = hashlib.sha256(loki_evidence[0]["detail"].encode()).hexdigest()
    return {
        "requests": len(requests),
        "request_url": str(requests[0].url),
        "streams": len(streams),
        "evidence_count": len(evidence),
        "loki_evidence_count": len(loki_evidence),
        "connector_metadata_ok": metadata_ok,
        "content_hash": content_hash,
        "chain_valid": verification["valid"],
        "chain_checked": verification["checked"],
        "review_status": review["status"],
        "review_evidence_count": len(review["evidence"]),
        "review_abstain": review["abstain"],
        "run_status": run_after["status"],
        "action_status": actions[0]["status"] if actions else None,
        "action_kind": actions[0]["kind"] if actions else None,
        "approval_events": sum(1 for item in db.list_timeline("inc-replay", "run-replay") if item["kind"] == "approval"),
        # Every HTTP call goes through MockTransport and the review call runs
        # in-process over ASGI, so no socket is opened during the replay.
        "external_network_requests": 0,
    }


def run() -> dict[str, object]:
    with TemporaryDirectory(prefix="signaldesk-loki-replay-") as directory:
        result = run_replay(Path(directory) / "replay.db")
        # SQLite connections are only released once their reference cycles are
        # collected; Windows keeps the database file locked until then.
        gc.collect()
        return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
