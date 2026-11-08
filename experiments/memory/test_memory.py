from datetime import datetime, timezone

from memory_core import B0Memory, Fact


def test_lifecycle_and_supersede():
    memory = B0Memory()
    old = Fact("old", "svc.owner", "team-a", "inc-1", "2026-01-01T00:00:00Z", 0.8)
    new = Fact("new", "svc.owner", "team-b", "inc-2", "2026-02-01T00:00:00Z", 0.95)
    memory.add(old)
    memory.add(new)
    for fact in (old, new):
        memory.transition(fact.id, "verified")
        memory.transition(fact.id, "approved")
        memory.transition(fact.id, "active")
    memory.supersede("old", "new")
    assert memory.query("svc.owner").value == "team-b"
    assert memory.query_timed("svc.owner", "2026-01-15T00:00:00Z").value == "team-a"


def test_tombstone_removes_fact():
    memory = B0Memory()
    fact = Fact("fact", "svc.timeout", "200ms", "inc", "2026-01-01T00:00:00Z", 0.9, "active")
    memory.add(fact)
    assert memory.query("svc.timeout") is not None
    memory.tombstone("fact", "2026-03-01T00:00:00Z")
    assert memory.query("svc.timeout") is None

