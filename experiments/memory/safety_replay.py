"""Small deterministic replay for the opt-in B0 contradiction safety gate."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from memory_core import B0Memory, Fact
from safety_gate import assess_key

ROOT = Path(__file__).resolve().parent


def stamp(day: int) -> str:
    value = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)
    return value.isoformat().replace("+00:00", "Z")


def promote(store: B0Memory, fact: Fact) -> None:
    store.add(fact)
    for status in ("verified", "approved", "active"):
        store.transition(fact.id, status)


def build_cases() -> list[dict]:
    cases: list[dict] = []
    for index in range(25):
        key = f"service-{index:03d}.owner"
        cases.append({
            "kind": "single",
            "key": key,
            "facts": [Fact(f"single-{index}", key, f"team-{index % 5}", f"postmortem-{index}", stamp(index), .85, "active")],
            "expected": "selected",
        })
    for index in range(25):
        key = f"service-{index:03d}.timeout"
        cases.append({
            "kind": "ambiguous_conflict",
            "key": key,
            "facts": [
                Fact(f"conflict-a-{index}", key, "200ms", f"incident-a-{index}", stamp(40 + index), .80, "active"),
                Fact(f"conflict-b-{index}", key, "500ms", f"incident-b-{index}", stamp(41 + index), .82, "active"),
            ],
            "expected": "abstain",
        })
    for index in range(20):
        key = f"service-{index:03d}.threshold"
        cases.append({
            "kind": "priority_conflict",
            "key": key,
            "facts": [
                Fact(f"priority-low-{index}", key, "70%", "dashboard", stamp(70 + index), .95, "active"),
                Fact(f"priority-high-{index}", key, "80%", "change-record", stamp(71 + index), .60, "active"),
            ],
            "priority": {"dashboard": 0, "change-record": 2},
            "expected": "selected",
        })
    for index in range(10):
        key = f"service-{index:03d}.region"
        cases.append({
            "kind": "low_confidence",
            "key": key,
            "facts": [Fact(f"low-{index}", key, "unknown", f"chat-{index}", stamp(100 + index), .20, "active")],
            "expected": "abstain",
        })
    for index in range(10):
        key = f"service-{index:03d}.deleted"
        cases.append({
            "kind": "tombstone",
            "key": key,
            "facts": [Fact(f"deleted-{index}", key, "retired", f"incident-{index}", stamp(120 + index), .90, "tombstone")],
            "expected": "abstain",
        })
    for index in range(10):
        key = f"service-{index:03d}.missing"
        cases.append({"kind": "ood", "key": key, "facts": [], "expected": "abstain"})
    return cases


def run() -> dict:
    cases = build_cases()
    selected = abstained = correct = 0
    baseline_conflict_selections = 0
    unsafe_stale_or_deleted = 0
    by_kind: dict[str, dict[str, int]] = {}
    for case in cases:
        store = B0Memory()
        for fact in case["facts"]:
            store.add(fact)
        result = assess_key(case["facts"], case["key"], source_priority=case.get("priority"))
        decision = result["decision"]
        selected += decision == "selected"
        abstained += decision == "abstain"
        correct += decision == case["expected"]
        if case["kind"] == "ambiguous_conflict" and store.query(case["key"]) is not None:
            baseline_conflict_selections += 1
        if case["kind"] == "tombstone" and result["selected"] is not None:
            unsafe_stale_or_deleted += 1
        row = by_kind.setdefault(case["kind"], {"count": 0, "correct": 0})
        row["count"] += 1
        row["correct"] += int(decision == case["expected"])
    return {
        "cases": len(cases),
        "selected": selected,
        "abstained": abstained,
        "decision_accuracy": round(correct / len(cases), 4),
        "baseline_ambiguous_conflict_selections": baseline_conflict_selections,
        "safety_gate_stale_or_deleted_use": unsafe_stale_or_deleted,
        "by_kind": by_kind,
        "notes": [
            "Synthetic exact-key replay; it measures the gate contract, not semantic contradiction detection.",
            "B0 remains unchanged and is used only to show the unsafe latest-value baseline on conflicts.",
        ],
    }


if __name__ == "__main__":
    results = run()
    (ROOT / "safety_replay_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
