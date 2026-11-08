from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from memory_core import B0Memory, Fact, NoMemoryBaseline, percentile_latency


ROOT = Path(__file__).resolve().parent


def iso(day: int, hour: int = 12) -> str:
    return (datetime(2026, 1, 1, hour, tzinfo=timezone.utc) + timedelta(days=day)).isoformat().replace("+00:00", "Z")


def build_dataset() -> tuple[B0Memory, list[Fact], list[tuple[str, str, str]], dict[str, str]]:
    store = B0Memory()
    all_facts: list[Fact] = []
    queries: list[tuple[str, str, str]] = []
    for index in range(30):
        service = f"service-{index}"
        owner_key = f"{service}.owner"
        timeout_key = f"{service}.timeout"
        owner = Fact(f"fact-{index}-owner", owner_key, f"team-{index % 3}", f"incident-{index:03d}", iso(index), 0.88, "candidate")
        timeout = Fact(f"fact-{index}-timeout", timeout_key, f"{100 + (index % 4) * 50}ms", f"incident-{index:03d}", iso(index), 0.92, "candidate")
        for fact in (owner, timeout):
            store.add(fact)
            store.transition(fact.id, "verified")
            store.transition(fact.id, "approved")
            store.transition(fact.id, "active")
            all_facts.append(fact)
            queries.append((fact.key, fact.value, fact.effective_at))

    # Ten controlled updates test temporal selection and supersession.
    for update_index in range(10):
        old = all_facts[update_index * 2]
        new = Fact(f"fact-update-{update_index}", old.key, f"team-{(update_index + 1) % 3}", f"incident-update-{update_index:03d}", iso(60 + update_index), 0.97, "candidate", supersedes=old.id)
        store.add(new)
        store.transition(new.id, "verified")
        store.transition(new.id, "approved")
        store.supersede(old.id, new.id)
        all_facts.append(new)
    current_expected = {key: value for key, value, _ in queries}
    for fact in all_facts[-10:]:
        current_expected[fact.key] = fact.value
    return store, all_facts, queries, current_expected


def main() -> None:
    store, facts, queries, current_expected = build_dataset()
    baseline = NoMemoryBaseline()
    b0_results, b0_p50 = percentile_latency(lambda key, at: store.query(key, at), [(key, None) for key, _, _ in queries])
    base_results, base_p50 = percentile_latency(lambda key, at: baseline.query(key, at), [(key, None) for key, _, _ in queries])
    expected = [current_expected[key] for key, _, _ in queries]
    b0_hits = sum(result is not None and result.value == value for result, value in zip(b0_results, expected)) / len(expected)
    base_hits = sum(result is not None and result.value == value for result, value in zip(base_results, expected)) / len(expected)

    temporal_probes = [(key, when, expected_value) for key, expected_value, when in queries[:20]]
    temporal_results = [store.query_timed(key, when) for key, when, _ in temporal_probes]
    temporal_hit = sum(result is not None and result.value == expected_value for result, (_, _, expected_value) in zip(temporal_results, temporal_probes)) / len(temporal_probes)

    updated = facts[-10:]
    conflict_resolution = sum(store.query(fact.key).id == fact.id for fact in updated) / len(updated)
    deleted_id = facts[0].id
    store.tombstone(deleted_id, iso(100))
    deletion_residual = int(store.query(facts[0].key) is not None and store.query(facts[0].key).id == deleted_id)

    results = {
        "dataset": {"incidents": 30, "base_queries": 60, "temporal_probes": len(temporal_probes), "updates": 10},
        "no_memory": {"factual_hit": round(base_hits, 4), "p50_latency_ms": round(base_p50, 4)},
        "b0": {"factual_hit": round(b0_hits, 4), "time_consistency": round(temporal_hit, 4), "conflict_resolution": round(conflict_resolution, 4), "deletion_residual": deletion_residual, "p50_latency_ms": round(b0_p50, 4)},
        "notes": ["Synthetic deterministic experiment; no model or external service used.", "A real memory decision still needs noisy paraphrase, OOD and larger-scale evaluation."],
    }
    (ROOT / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()

