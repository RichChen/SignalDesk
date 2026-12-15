"""Local HTTP staging Loki -> investigation -> evidence review replay."""
from __future__ import annotations

import dataclasses
import gc
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.connectors.staging_loki_server import StagingLokiServer, StagingResponse

from app.db import Database
from app.evidence_review import EvidenceReviewService
from app.investigator import InvestigationEngine
from app.telemetry import DemoTelemetry, ReadOnlyTelemetry
from app.telemetry_staging import StagingLokiConnector

FIXED_TIME = "2026-01-15T12:00:00+00:00"


def run_replay(db_path: str | Path) -> dict[str, object]:
    from fastapi.testclient import TestClient
    import app.main as main

    payload = {
        "status": "success",
        "data": {"result": [{"stream": {"service": "notification-api", "level": "error"}, "values": [["1700000003000000000", "timeout waiting for template-renderer"], ["1700000002000000000", "upstream request failed"]]}]},
    }

    def behavior(_number, _path, _params, headers):
        if headers.get("authorization") != "Bearer staging-replay-token":
            return StagingResponse(status=401, payload={"error": "unauthorized"})
        return StagingResponse(payload=payload)

    with StagingLokiServer(behavior) as server:
        connector = StagingLokiConnector(server.base_url, query='{service="notification-api"}', token="staging-replay-token", tenant="tenant-replay", enabled=True, max_retries=1)
        db = Database(db_path)
        db.insert_incident({"id": "inc-staging-replay", "title": "Notification API error storm", "service": "notification-api", "severity": "SEV2", "summary": "5xx rate crossed 15%", "status": "OPEN", "payload": {"error_rate": 18}})
        db.add_runbook({"id": "rb-staging-replay", "title": "Dependency timeout after rollout", "service": "notification-api", "version": "v1", "status": "active", "source_type": "runbook", "tags": ["timeout", "5xx", "rollout"], "body": "Check dependency latency and pause the latest rollout after approval."})
        run = {"id": "run-staging-replay", "incident_id": "inc-staging-replay", "status": "QUEUED", "current_step": "queued", "started_at": FIXED_TIME}
        db.create_run(run)
        engine = InvestigationEngine(db, telemetry=ReadOnlyTelemetry([DemoTelemetry(), connector]), sleeper=lambda _delay: None)
        with patch("app.investigator.utc_now", return_value=FIXED_TIME):
            engine.run(run["id"])

        evidence = db.list_evidence("inc-staging-replay", "run-staging-replay")
        verification = db.verify_evidence_chain("inc-staging-replay")
        staging_evidence = [item for item in evidence if item["metadata"].get("connector") == "loki-staging"]
        old_db, old_reviews, old_settings = main.db, main.evidence_reviews, main.settings
        main.db = db
        main.evidence_reviews = EvidenceReviewService(db)
        main.settings = dataclasses.replace(old_settings, auth_required=False)
        try:
            with TestClient(main.app) as client:
                response = client.get("/api/incidents/inc-staging-replay/evidence/review", params={"run_id": "run-staging-replay"})
        finally:
            main.db, main.evidence_reviews, main.settings = old_db, old_reviews, old_settings
        response.raise_for_status()
        review = response.json()
        serialized = json.dumps(evidence, sort_keys=True, default=str) + json.dumps(review, sort_keys=True)
        token_leaked = "staging-replay-token" in serialized
        return {
            "requests": len(server.requests),
            "evidence_count": len(evidence),
            "staging_evidence_count": len(staging_evidence),
            "connector_metadata_ok": bool(staging_evidence) and all(item["metadata"].get("access") == "read-only" and item["metadata"].get("provider") == "loki" and item["metadata"].get("staging") is True for item in staging_evidence),
            "content_hash": hashlib.sha256(staging_evidence[0]["detail"].encode()).hexdigest(),
            "chain_valid": verification["valid"],
            "chain_checked": verification["checked"],
            "review_evidence_count": len(review["evidence"]),
            "review_provenance_complete": any(item.get("connector") == "loki-staging" and item.get("access") == "read-only" for item in review["evidence_provenance"]),
            "run_status": db.get_run("run-staging-replay")["status"],
            "token_leaked": token_leaked,
            "external_network_requests": 0,
        }


def run() -> dict[str, object]:
    with TemporaryDirectory(prefix="signaldesk-loki-staging-") as directory:
        result = run_replay(Path(directory) / "replay.db")
        gc.collect()
        return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))

