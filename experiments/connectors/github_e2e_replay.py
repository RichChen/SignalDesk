"""Deterministic GitHub deploy-diff connector -> investigation -> review replay.

The replay uses ``httpx.MockTransport`` and the deterministic model provider. It
never opens a socket and records the product-facing evidence/review contract,
including that the optional GitHub token reaches the request header only.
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

# Allow direct execution (``python experiments/connectors/github_e2e_replay.py``)
# from the repository root without installing the package.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.evidence_review import EvidenceReviewService
from app.investigator import InvestigationEngine
from app.telemetry import DemoTelemetry, ReadOnlyTelemetry
from app.telemetry_github import GitHubDeployDiffConnector

FIXED_TIME = "2026-01-15T12:00:00+00:00"
REPO = "acme/notification-api"
BASE_SHA = "0b5f4c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f6a7b"
HEAD_SHA = "9c8b7a6f5e4d3c2b1a0f9e8d7c6b5a4938271605"
TOKEN = "ghp_replay_token_must_never_appear_in_evidence"


def _compare_payload() -> dict[str, object]:
    return {
        "status": "ahead",
        "ahead_by": 2,
        "behind_by": 0,
        "total_commits": 2,
        "base_commit": {"sha": BASE_SHA},
        "commits": [
            {
                "sha": "1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b",
                "commit": {
                    "message": "fix: wait for template-renderer warmup before traffic",
                    "author": {"date": "2026-01-15T11:41:00Z"},
                },
            },
            {
                "sha": "2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c",
                "commit": {
                    "message": "chore: bump template-renderer to 4.2.1\n\nNo behaviour change intended.",
                    "author": {"date": "2026-01-15T11:48:00Z"},
                },
            },
        ],
        "files": [
            {"filename": "app/template.py", "status": "modified", "additions": 14, "deletions": 3, "changes": 17},
            {"filename": "deploy/template-renderer.yaml", "status": "modified", "additions": 2, "deletions": 2, "changes": 4},
        ],
    }


def run_replay(db_path: str | Path) -> dict[str, object]:
    """Run one offline connector replay and return stable summary metrics."""
    try:
        from fastapi.testclient import TestClient
        import app.main as main
    except ModuleNotFoundError as exc:
        if exc.name == "fastapi":
            raise RuntimeError("github replay requires the app dependencies, including fastapi") from exc
        raise

    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_compare_payload())

    connector = GitHubDeployDiffConnector(
        "https://api.github.replay",
        repo=REPO,
        base_ref="v2026.11.07.2",
        head_ref="v2026.11.07.3",
        token=TOKEN,
        transport=httpx.MockTransport(handler),
        enabled=True,
        timeout=2.0,
        max_files=5,
    )
    telemetry = ReadOnlyTelemetry([DemoTelemetry(), connector])
    db = Database(db_path)
    db.insert_incident({
        "id": "inc-replay",
        "title": "Notification API error storm after rollout",
        "service": "notification-api",
        "severity": "SEV2",
        "summary": "5xx rate crossed 15% right after the template-renderer rollout",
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
    github_evidence = [item for item in evidence if item["metadata"].get("provider") == "github"]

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
    metadata_ok = bool(github_evidence) and all(
        item["metadata"].get("connector") == "github-http"
        and item["metadata"].get("access") == "read-only"
        and item["metadata"].get("provider") == "github"
        and item["metadata"].get("repo") == REPO
        for item in github_evidence
    )
    content_hash = hashlib.sha256(github_evidence[0]["detail"].encode()).hexdigest()

    # The token is allowed in the request header only. Every persisted or
    # product-facing field is serialized and checked for the raw value.
    serialized_evidence = json.dumps(evidence, sort_keys=True, default=str)
    serialized_review = json.dumps(review, sort_keys=True, default=str)
    token_leaked = TOKEN in serialized_evidence or TOKEN in serialized_review
    if token_leaked:  # pragma: no cover - defensive guard for the replay report
        raise RuntimeError("github token leaked into evidence or review payload")

    return {
        "requests": len(requests),
        "request_method": requests[0].method if requests else None,
        "request_url": str(requests[0].url) if requests else None,
        "authorization_header_present": bool(
            requests and requests[0].headers.get("Authorization") == f"Bearer {TOKEN}"
        ),
        "repository": REPO,
        "commits_in_mock": len(_compare_payload()["commits"]),
        "evidence_count": len(evidence),
        "github_evidence_count": len(github_evidence),
        "connector_metadata_ok": metadata_ok,
        "content_hash": content_hash,
        "chain_valid": verification["valid"],
        "chain_checked": verification["checked"],
        "review_status": review["status"],
        "review_evidence_count": len(review["evidence"]),
        "review_abstain": review["abstain"],
        "review_provenance_complete": all(
            entry.get("connector") == "github-http" and entry.get("access") == "read-only"
            for entry in review["evidence_provenance"]
            if entry.get("provider") == "github"
        ) and any(entry.get("provider") == "github" for entry in review["evidence_provenance"]),
        "run_status": run_after["status"],
        "action_status": actions[0]["status"] if actions else None,
        "action_kind": actions[0]["kind"] if actions else None,
        "approval_events": sum(1 for item in db.list_timeline("inc-replay", "run-replay") if item["kind"] == "approval"),
        "token_leaked": token_leaked,
        # Every HTTP call goes through MockTransport and the review call runs
        # in-process over ASGI, so no socket is opened during the replay.
        "external_network_requests": 0,
    }


def run() -> dict[str, object]:
    with TemporaryDirectory(prefix="signaldesk-github-replay-") as directory:
        result = run_replay(Path(directory) / "replay.db")
        # SQLite connections are only released once their reference cycles are
        # collected; Windows keeps the database file locked until then.
        gc.collect()
        return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
