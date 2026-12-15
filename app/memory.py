from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from .db import Database, utc_now
from .memory_safety import assess_key


MEMORY_STATES = {"candidate", "verified", "approved", "active", "superseded", "tombstone"}
ALLOWED_TRANSITIONS = {
    "candidate": {"verified", "tombstone"},
    "verified": {"approved", "candidate", "tombstone"},
    "approved": {"active", "superseded", "tombstone"},
    "active": {"superseded", "tombstone"},
    "superseded": {"tombstone"},
    "tombstone": set(),
}


@dataclass(frozen=True)
class MemoryRecord:
    id: str
    content: str
    service: str | None
    status: str
    source_event: str
    effective_at: str
    confidence: float
    supersedes_id: str | None
    created_at: str
    updated_at: str
    tombstoned_at: str | None = None
    tenant_id: str = "ten-default"


class MemoryService:
    """Curated long-term memory with explicit promotion and deletion semantics."""

    def __init__(self, db: Database):
        self.db = db

    def create(self, *, content: str, source_event: str, effective_at: str | None = None, service: str | None = None, confidence: float = 0.5, supersedes_id: str | None = None, tenant_id: str | None = None) -> dict[str, Any]:
        if not content.strip():
            raise ValueError("content must not be empty")
        if not source_event.strip():
            raise ValueError("source_event must not be empty")
        if not 0 <= confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        now = utc_now()
        record = {
            "id": f"mem-{uuid.uuid4().hex[:10]}", "content": content.strip(), "service": service,
            "status": "candidate", "source_event": source_event, "effective_at": effective_at or now,
            "confidence": confidence, "supersedes_id": supersedes_id, "created_at": now, "updated_at": now,
            "tombstoned_at": None, "tenant_id": tenant_id or "ten-default",
        }
        self.db.create_memory(record)
        return record

    def transition(self, memory_id: str, new_status: str, *, tenant_id: str | None = None) -> dict[str, Any]:
        if new_status not in MEMORY_STATES:
            raise ValueError(f"unknown memory state: {new_status}")
        current = self.db.get_memory(memory_id, tenant_id=tenant_id)
        if not current:
            raise KeyError(memory_id)
        if new_status not in ALLOWED_TRANSITIONS[current["status"]]:
            raise ValueError(f"invalid transition {current['status']} -> {new_status}")
        return self.db.update_memory_status(memory_id, new_status, tenant_id=tenant_id)

    def assess_key(self, key: str, *, at: str | None = None, source_priority: dict[str, int] | None = None, contradiction_window_days: int = 30, min_confidence: float = 0.5, tenant_id: str | None = None) -> dict[str, Any]:
        """Opt-in deterministic assessment of service-scoped memory values.

        Existing memory retrieval and lifecycle operations remain unchanged.
        ``service`` is used as the assessment key and ``content`` as its value.
        """
        return assess_key(
            self.db.list_memories(tenant_id=tenant_id),
            key,
            at=at,
            source_priority=source_priority,
            contradiction_window_days=contradiction_window_days,
            min_confidence=min_confidence,
        )

    def list_active(self, service: str | None = None, *, tenant_id: str | None = None) -> list[dict[str, Any]]:
        return self.db.list_memories(status="active", service=service, tenant_id=tenant_id)

    def list(self, status: str | None = None, service: str | None = None, *, tenant_id: str | None = None) -> list[dict[str, Any]]:
        if status and status not in MEMORY_STATES:
            raise ValueError(f"unknown memory state: {status}")
        return self.db.list_memories(status=status, service=service, tenant_id=tenant_id)

