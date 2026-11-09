"""Deterministic safety checks layered on top of B0."""
from __future__ import annotations
from datetime import timedelta
from typing import Iterable, Mapping
try:
    from .memory_core import Fact, parse_time
except ImportError:
    from memory_core import Fact, parse_time

def assess_key(facts: Iterable[Fact], key: str, *, at: str | None = None,
               source_priority: Mapping[str, int] | None = None,
               contradiction_window_days: int = 30, min_confidence: float = 0.5,
               confidence_margin: float = 0.15) -> dict:
    """Select a fact only when contemporaneous conflicts have a clear signal."""
    source_priority = source_priority or {}
    at_dt = parse_time(at) if at else None
    candidates = []
    for fact in facts:
        if fact.key.lower() != key.strip().lower() or fact.status not in {"approved", "active", "superseded"}:
            continue
        effective = parse_time(fact.effective_at)
        if at_dt and effective > at_dt:
            continue
        if fact.status == "superseded" and (not at_dt or not fact.superseded_at or at_dt >= parse_time(fact.superseded_at)):
            continue
        if fact.confidence >= min_confidence:
            candidates.append(fact)
    if not candidates:
        return {"decision": "abstain", "reason": "no_eligible_fact", "selected": None, "conflicts": []}
    candidates.sort(key=lambda f: (parse_time(f.effective_at), source_priority.get(f.source_event, 0), f.confidence), reverse=True)
    selected = candidates[0]
    window = timedelta(days=contradiction_window_days)
    conflicts = [f for f in candidates[1:] if f.value != selected.value and abs(parse_time(selected.effective_at) - parse_time(f.effective_at)) <= window]
    if not conflicts:
        return {"decision": "selected", "reason": "single_value", "selected": selected, "conflicts": []}
    rival = max(conflicts, key=lambda f: (source_priority.get(f.source_event, 0), f.confidence, parse_time(f.effective_at)))
    priority_gap = source_priority.get(selected.source_event, 0) - source_priority.get(rival.source_event, 0)
    confidence_gap = selected.confidence - rival.confidence
    if priority_gap <= 0 and confidence_gap < confidence_margin:
        return {"decision": "abstain", "reason": "unresolved_contradiction", "selected": None, "conflicts": conflicts}
    return {"decision": "selected", "reason": "resolved_by_priority_or_confidence", "selected": selected, "conflicts": conflicts}

