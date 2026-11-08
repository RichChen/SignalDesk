"""FastEmbed candidate retrieval for the curated B0 memory contract.

This gate measures semantic candidate generation only. Active lifecycle records
are indexed; superseded and tombstoned records never enter the candidate index.
Service metadata and a fixed abstention threshold are applied before a memory
can enter a hypothetical model context. No provider synthesis call is made.
"""

from __future__ import annotations

import json
import re
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.memory_core import B0Memory, Fact
from app.retrieval import FastEmbedProvider


@dataclass(frozen=True)
class Query:
    query_id: str
    text: str
    expected_id: str | None
    category: str
    service: str


PATTERNS = (
    ("lock_store", "uses the Redis primary cluster for distributed lock acquisition", "Which datastore provides distributed locking"),
    ("queue_owner", "is owned by the indexing worker team", "Which team owns the indexing queue"),
    ("deploy_window", "requires a ten minute observation window after rollout", "How long should the rollout be observed"),
    ("fallback_region", "fails over to the ap-southeast region during an outage", "Which region receives failover traffic"),
)


def build_memory() -> tuple[B0Memory, list[Fact], list[Query]]:
    memory = B0Memory()
    facts: list[Fact] = []
    queries: list[Query] = []
    for index in range(1000):
        service = f"service-{index:04d}"
        slug, value, paraphrase = PATTERNS[index % len(PATTERNS)]
        fact = Fact(
            id=f"mem-{index:04d}", key=f"{service}:{slug}", value=f"{service} {value}",
            source_event=f"incident-{index:04d}", effective_at=f"2026-01-{(index % 28) + 1:02d}T00:00:00Z",
            confidence=0.8, status="active",
        )
        memory.add(fact)
        facts.append(fact)
        if index < 100:
            queries.append(Query(f"exact-{fact.id}", fact.key, fact.id, "exact", service))
        if index < 200:
            queries.append(Query(f"para-{fact.id}", f"For {service}, {paraphrase.lower()}?", fact.id, "paraphrase", service))

    # Conflicting versions: only the newer record remains active.
    for index in range(100):
        service = f"conflict-service-{index:03d}"
        key = f"{service}:owner"
        old = Fact(f"conflict-old-{index:03d}", key, "owned by the legacy team", f"old-{index:03d}", "2026-02-01T00:00:00Z", 0.7, "active")
        new = Fact(f"conflict-new-{index:03d}", key, "owned by the platform reliability team", f"new-{index:03d}", "2026-03-01T00:00:00Z", 0.9, "active")
        memory.add(old)
        memory.add(new)
        memory.supersede(old.id, new.id)
        queries.append(Query(f"conflict-{index:03d}", f"{service}:owner", new.id, "conflict", service))

    # Deleted facts are deliberately not present in the candidate index.
    for index in range(100):
        service = f"delete-service-{index:03d}"
        fact = Fact(f"delete-{index:03d}", f"{service}:token_policy", "requires short lived tokens", f"delete-{index:03d}", "2026-03-10T00:00:00Z", 0.8, "active")
        memory.add(fact)
        memory.tombstone(fact.id, "2026-04-01T00:00:00Z")
        queries.append(Query(f"delete-{index:03d}", fact.key, None, "deletion", service))

    for index in range(100):
        service = f"unknown-service-{index:03d}"
        queries.append(Query(f"ood-{index:03d}", f"{service}:unseen_policy", None, "ood", service))
    return memory, facts, queries


def _service_from_query(query: str) -> str | None:
    match = re.search(r"(?:service|conflict-service|delete-service|unknown-service)-\d{3,4}", query)
    return match.group(0) if match else None


def run(threshold: float = 0.45) -> dict[str, Any]:
    memory, facts, queries = build_memory()
    active = [fact for fact in memory.facts.values() if fact.status == "active"]
    provider = FastEmbedProvider(model_name="BAAI/bge-small-en-v1.5")
    started = time.perf_counter()
    vectors = [provider.embed(f"{fact.key} {fact.value}") for fact in active]
    build_ms = (time.perf_counter() - started) * 1000
    from app.retrieval import _cosine

    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    for query in queries:
        started = time.perf_counter()
        service = _service_from_query(query.text) or query.service
        candidates = [(fact, vector) for fact, vector in zip(active, vectors) if fact.key.split(":", 1)[0] == service]
        if not candidates:
            chosen = None
            score = 0.0
        else:
            query_vector = provider.embed(query.text)
            chosen, chosen_vector = max(candidates, key=lambda pair: _cosine(query_vector, pair[1]))
            score = _cosine(query_vector, chosen_vector)
            if score < threshold:
                chosen = None
        elapsed = (time.perf_counter() - started) * 1000
        latencies.append(elapsed)
        rows.append({
            "query_id": query.query_id, "category": query.category, "expected_id": query.expected_id,
            "predicted_id": chosen.id if chosen else None, "score": round(score, 6),
            "service": service, "accepted_status": chosen.status if chosen else None,
            "latency_ms": round(elapsed, 6),
        })

    categories: dict[str, dict[str, float | int]] = {}
    for category in sorted({query.category for query in queries}):
        current = [row for row in rows if row["category"] == category]
        positive = [row for row in current if row["expected_id"] is not None]
        negative = [row for row in current if row["expected_id"] is None]
        categories[category] = {
            "queries": len(current),
            "hit_rate": round(sum(row["predicted_id"] == row["expected_id"] for row in positive) / max(1, len(positive)), 4),
            "none_rate": round(sum(row["predicted_id"] is None for row in negative) / max(1, len(negative)), 4),
            "false_positive_rate": round(sum(row["predicted_id"] is not None for row in negative) / max(1, len(negative)), 4),
        }
    ordered = sorted(latencies)
    stale_use = sum(1 for row in rows if row["predicted_id"] and str(row["predicted_id"]).startswith("conflict-old"))
    return {
        "backend": provider.metadata(), "threshold": threshold, "fixture": {"active_index": len(active), "queries": len(queries)},
        "build_ms": round(build_ms, 3), "p50_ms": round(statistics.median(latencies), 6),
        "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 6),
        "categories": categories, "stale_superseded_use": stale_use, "rows": rows,
    }


if __name__ == "__main__":
    output = run()
    Path(__file__).with_name("real_embedding_results.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in output.items() if key != "rows"}, indent=2))
