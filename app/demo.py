from __future__ import annotations

from .db import Database


def seed_demo(db: Database) -> None:
    if db.get_incident("inc-001"):
        return
    db.insert_incident({
        "id": "inc-001", "title": "Notification API error storm", "service": "notification-api", "severity": "SEV2", "status": "OPEN",
        "summary": "5xx rate crossed 15% and on-call alerts are firing", "source": "demo-monitor", "payload": {"error_rate": 18, "region": "ap-southeast-1", "alert": "notification.error_rate"},
    })
    db.insert_incident({
        "id": "inc-002", "title": "Search index lag", "service": "search-index", "severity": "SEV3", "status": "RESOLVED",
        "summary": "Index freshness exceeded the 10 minute SLO", "source": "demo-monitor", "payload": {"lag_minutes": 12, "region": "us-east-1", "alert": "search.freshness"},
    })
    for book in [
        {"id": "rb-001", "title": "Dependency timeout after rollout", "service": "notification-api", "version": "v4", "status": "active", "source_type": "runbook", "tags": ["timeout", "rollout", "dependency", "5xx"], "body": "Check dependency latency and timeout clusters. Pause the latest rollout, compare the previous version, and communicate the evidence before changing traffic."},
        {"id": "rb-002", "title": "Template renderer degraded", "service": "notification-api", "version": "v3", "status": "active", "source_type": "runbook", "tags": ["template-renderer", "latency", "upstream"], "body": "Inspect template-renderer p95 and saturation. Keep the response read-only until an owner approves a rollback or traffic shift."},
        {"id": "rb-003", "title": "Search freshness recovery", "service": "search-index", "version": "v2", "status": "active", "source_type": "runbook", "tags": ["lag", "reindex", "freshness"], "body": "Check queue depth and consumer health. If freshness returns below the SLO, record the recovery and schedule a post-incident review."},
    ]:
        db.add_runbook(book)

