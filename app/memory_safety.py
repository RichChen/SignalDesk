"""Deterministic, opt-in safety assessment for persisted memories.

This is intentionally a small adaptation of the offline memory safety gate.
It accepts mappings so callers can use database rows without a model.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping

def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def assess_key(
    records: Iterable[Mapping[str, Any]],
    key: str,
    *,
    at: str | None = None,
    source_priority: Mapping[str, int] | None = None,
    contradiction_window_days: int = 30,
    min_confidence: float = 0.5,
) -> dict[str, Any]:
    """Assess records sharing ``key`` and abstain on unresolved conflicts.

    Records use ``key``/``value`` when supplied. Database memory rows can use
    ``service`` as their key and ``content`` as their value.
    """
    if contradiction_window_days < 0:
        raise ValueError("contradiction_window_days must be non-negative")
    if not 0 <= min_confidence <= 1:
        raise ValueError("min_confidence must be between 0 and 1")
    source_priority = source_priority or {}
    at_dt = parse_time(at) if at else None
    candidates: list[Mapping[str, Any]] = []
    wanted = key.strip().lower()
    for record in records:
        record_key = str(record.get("key", record.get("service", "")))
        status = record.get("status")
        if record_key.lower() != wanted or status not in {"approved", "active", "superseded"}:
            continue
        effective_at = str(record["effective_at"])
        effective = parse_time(effective_at)
        if at_dt and effective > at_dt:
            continue
        superseded_at = record.get("superseded_at")
        if status == "superseded" and (not at_dt or not superseded_at or at_dt >= parse_time(str(superseded_at))):
            continue
        if float(record.get("confidence", 0)) >= min_confidence:
            candidates.append(record)
    if not candidates:
        return {"decision": "abstain", "reason": "no_eligible_fact", "selected": None, "conflicts": []}

    def sort_key(record: Mapping[str, Any]) -> tuple[Any, int, float]:
        return (parse_time(str(record["effective_at"])), source_priority.get(str(record.get("source_event", "")), 0), float(record.get("confidence", 0)))

    candidates.sort(key=sort_key, reverse=True)
    selected = candidates[0]
    selected_value = selected.get("value", selected.get("content"))
    window = timedelta(days=contradiction_window_days)
    conflicts = [
        record for record in candidates[1:]
        if record.get("value", record.get("content")) != selected_value
        and abs(parse_time(str(selected["effective_at"])) - parse_time(str(record["effective_at"]))) <= window
    ]
    if not conflicts:
        return {"decision": "selected", "reason": "single_value", "selected": dict(selected), "conflicts": []}
    rival = max(conflicts, key=sort_key)
    priority_gap = source_priority.get(str(selected.get("source_event", "")), 0) - source_priority.get(str(rival.get("source_event", "")), 0)
    confidence_gap = float(selected.get("confidence", 0)) - float(rival.get("confidence", 0))
    if priority_gap <= 0 and confidence_gap < 0.15:
        return {"decision": "abstain", "reason": "unresolved_contradiction", "selected": None, "conflicts": [dict(item) for item in conflicts]}
    return {"decision": "selected", "reason": "resolved_by_priority_or_confidence", "selected": dict(selected), "conflicts": [dict(item) for item in conflicts]}
