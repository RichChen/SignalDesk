from __future__ import annotations

import re
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from statistics import median
from typing import Iterable


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass(frozen=True)
class Fact:
    id: str
    key: str
    value: str
    source_event: str
    effective_at: str
    confidence: float
    status: str = "candidate"
    supersedes: str | None = None
    superseded_at: str | None = None
    tombstoned_at: str | None = None


class B0Memory:
    """Small, inspectable fact memory with explicit lifecycle and tombstones."""

    def __init__(self) -> None:
        self.facts: dict[str, Fact] = {}

    def add(self, fact: Fact) -> None:
        if fact.id in self.facts:
            raise ValueError(f"duplicate fact id: {fact.id}")
        self.facts[fact.id] = fact

    def transition(self, fact_id: str, status: str) -> None:
        if fact_id not in self.facts:
            raise KeyError(fact_id)
        if status not in {"candidate", "verified", "approved", "active", "superseded", "tombstone"}:
            raise ValueError(status)
        self.facts[fact_id] = replace(self.facts[fact_id], status=status)

    def supersede(self, old_id: str, new_id: str) -> None:
        if old_id not in self.facts or new_id not in self.facts:
            raise KeyError((old_id, new_id))
        old = self.facts[old_id]
        new = self.facts[new_id]
        self.facts[old_id] = replace(old, status="superseded", superseded_at=new.effective_at)
        self.transition(new_id, "active")

    def tombstone(self, fact_id: str, when: str) -> None:
        if fact_id not in self.facts:
            raise KeyError(fact_id)
        self.facts[fact_id] = replace(self.facts[fact_id], status="tombstone", tombstoned_at=when)

    def query(self, query: str, at: str | None = None) -> Fact | None:
        """Query by exact key or key terms; returns only approved/active facts."""
        query_key = query.strip().lower()
        at_dt = parse_time(at) if at else None
        candidates: list[Fact] = []
        for fact in self.facts.values():
            if fact.status not in {"approved", "active", "superseded"}:
                continue
            if fact.key.lower() != query_key and query_key not in fact.key.lower():
                continue
            if at_dt and parse_time(fact.effective_at) > at_dt:
                continue
            if fact.status == "superseded" and (not at_dt or not fact.superseded_at or at_dt >= parse_time(fact.superseded_at)):
                continue
            candidates.append(fact)
        if not candidates:
            return None
        return max(candidates, key=lambda item: (parse_time(item.effective_at), item.confidence))

    def query_timed(self, key: str, at: str) -> Fact | None:
        return self.query(key, at=at)


class NoMemoryBaseline:
    """A session-local baseline: it cannot answer facts from prior incidents."""

    def __init__(self, current_facts: Iterable[Fact] = ()) -> None:
        self.current = {fact.key: fact for fact in current_facts}

    def query(self, query: str, at: str | None = None) -> Fact | None:
        return self.current.get(query)


def percentile_latency(fn, queries: list[tuple[str, str | None]]) -> tuple[list[Fact | None], float]:
    latencies: list[float] = []
    results: list[Fact | None] = []
    for query, at in queries:
        started = time.perf_counter()
        results.append(fn(query, at))
        latencies.append((time.perf_counter() - started) * 1000)
    return results, median(latencies)

