import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "experiments" / "memory"))
from memory_core import Fact
from safety_gate import assess_key

def test_abstains_on_contemporaneous_conflict_without_signal():
    facts = [Fact("a", "svc.owner", "team-a", "incident-a", "2026-01-01T00:00:00Z", .80, "active"), Fact("b", "svc.owner", "team-b", "incident-b", "2026-01-02T00:00:00Z", .82, "active")]
    result = assess_key(facts, "svc.owner")
    assert result["decision"] == "abstain"
    assert result["reason"] == "unresolved_contradiction"
    assert len(result["conflicts"]) == 1

def test_source_priority_resolves_conflict():
    facts = [Fact("old", "svc.timeout", "200ms", "low", "2026-01-01T00:00:00Z", .99, "active"), Fact("new", "svc.timeout", "500ms", "authoritative", "2026-01-03T00:00:00Z", .60, "active")]
    result = assess_key(facts, "svc.timeout", source_priority={"authoritative": 2, "low": 0})
    assert result["decision"] == "selected"
    assert result["selected"].value == "500ms"
    assert result["reason"] == "resolved_by_priority_or_confidence"
