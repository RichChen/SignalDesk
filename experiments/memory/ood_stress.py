from __future__ import annotations

import json
import tracemalloc
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from time import perf_counter

from memory_core import B0Memory, Fact, NoMemoryBaseline


ROOT = Path(__file__).resolve().parent


def stamp(day: int) -> str:
    return (datetime(2024, 1, 1, 12, tzinfo=timezone.utc) + timedelta(days=day)).isoformat().replace("+00:00", "Z")


def promote(store: B0Memory, fact: Fact) -> None:
    store.add(fact)
    for status in ("verified", "approved", "active"):
        store.transition(fact.id, status)


def timed(store: B0Memory, queries: list[tuple[str, str | None]]) -> tuple[list[Fact | None], dict[str, float]]:
    values: list[Fact | None] = []
    durations: list[float] = []
    for key, at in queries:
        started = perf_counter()
        values.append(store.query(key, at))
        durations.append((perf_counter() - started) * 1000)
    ordered = sorted(durations)
    p95 = ordered[max(0, int(len(ordered) * 0.95) - 1)]
    return values, {"p50_ms": round(median(durations), 4), "p95_ms": round(p95, 4)}


def build() -> tuple[B0Memory, list[Fact], list[Fact], list[tuple[str, str]]]:
    store = B0Memory()
    base: list[Fact] = []
    updates: list[Fact] = []
    # 500 services x owner + timeout = 1,000 facts.
    for index in range(500):
        service = f"service-{index:04d}"
        facts = [
            Fact(f"fact-{index}-owner", f"{service}.owner", f"team-{index % 17}", f"incident-{index:04d}", stamp(index % 90), 0.85, "candidate"),
            Fact(f"fact-{index}-timeout", f"{service}.timeout", f"{100 + index % 7 * 50}ms", f"incident-{index:04d}", stamp(index % 90), 0.90, "candidate"),
        ]
        for fact in facts:
            promote(store, fact)
            base.append(fact)

    # 100 superseding updates create temporal conflicts and stale-value probes.
    for index, old in enumerate(base[:100]):
        new = Fact(f"update-{index}", old.key, f"updated-{index}", f"postmortem-{index:04d}", stamp(120 + index), 0.98, "candidate", supersedes=old.id)
        promote(store, new)
        store.supersede(old.id, new.id)
        updates.append(new)

    ood = [(f"unknown-{index:04d}.owner", None) for index in range(100)]
    return store, base, updates, ood


def main() -> None:
    tracemalloc.start()
    store, base, updates, ood_queries = build()
    _, peak = tracemalloc.get_traced_memory()

    exact_queries = [(fact.key, None) for fact in base]
    noisy_queries = [(fact.key.upper(), None) for fact in base[:200]]
    temporal_queries = [(old.key, stamp(90)) for old in base[:100]]
    current_results, current_latency = timed(store, exact_queries)
    noisy_results, noisy_latency = timed(store, noisy_queries)
    temporal_results, temporal_latency = timed(store, temporal_queries)
    ood_results, ood_latency = timed(store, ood_queries)
    baseline = NoMemoryBaseline()
    baseline_results, baseline_latency = timed(baseline, exact_queries)

    expected_current = {fact.key: fact.value for fact in base}
    for fact in updates:
        expected_current[fact.key] = fact.value
    current_hit = sum(item is not None and item.value == expected_current[key] for item, (key, _) in zip(current_results, exact_queries)) / len(exact_queries)
    baseline_hit = sum(item is not None for item in baseline_results) / len(exact_queries)
    noisy_hit = sum(item is not None and item.value == expected_current[key.lower()] for item, (key, _) in zip(noisy_results, noisy_queries)) / len(noisy_queries)
    temporal_hit = sum(item is not None and item.value == old.value for item, old in zip(temporal_results, base[:100])) / len(temporal_results)
    stale_use = sum(item is not None and item.id in {fact.id for fact in base[:100]} for item in current_results[:100])

    tombstoned = base[100:200]
    for fact in tombstoned:
        store.tombstone(fact.id, stamp(200))
    deletion_residual = 0
    for fact in tombstoned:
        for _ in range(3):
            if store.query(fact.key) is not None and store.query(fact.key).id == fact.id:
                deletion_residual += 1
    ood_false_positive = sum(result is not None for result in ood_results)
    tracemalloc.stop()

    results = {
        "dataset": {"base_facts": len(base), "updates": len(updates), "exact_queries": len(exact_queries), "noisy_queries": len(noisy_queries), "temporal_queries": len(temporal_queries), "ood_queries": len(ood_queries)},
        "no_memory": {"exact_hit": round(baseline_hit, 4), "latency": baseline_latency},
        "b0": {
            "exact_hit": round(current_hit, 4), "noisy_case_hit": round(noisy_hit, 4), "temporal_consistency": round(temporal_hit, 4),
            "stale_use_count": stale_use, "deletion_residual": deletion_residual, "ood_false_positive": ood_false_positive,
            "latency": {"exact": current_latency, "noisy": noisy_latency, "temporal": temporal_latency, "ood": ood_latency},
            "peak_traced_bytes": peak,
        },
        "notes": [
            "Deterministic exact-key stress test; it does not establish semantic paraphrase or LLM/OOD reasoning quality.",
            "Noisy queries vary case only, so a semantic memory model still requires a separate benchmark.",
        ],
    }
    (ROOT / "ood_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()

