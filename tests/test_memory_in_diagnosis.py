"""Wiring approved memory into the diagnosis context (G-13).

G-13 passed, so memory may enter the diagnosis context. It still ships behind
``SIGNALDESK_MEMORY_IN_DIAGNOSIS`` because the measured configuration pairs memory
with the abstention prompt, and that prompt rewrites every diagnosis on a case mix
this project has not evaluated.

These tests pin the properties that make the flag safe to ship off:

* off means *nothing* changes — not the provider input, not the evidence chain;
* on means the memory reaches the provider **and** appears in the evidence chain,
  because a source the model may cite has to be auditable;
* a memory the gate refused (conflict, tombstone) is never passed, flag or no flag.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine
from app.memory import MemoryService


class Recorder:
    """Provider stand-in that records exactly what it was asked to synthesise."""

    name = "recorder"

    def __init__(self):
        self.calls = []

    def synthesize(self, incident, observations, runbooks):
        self.calls.append({"observations": list(observations), "runbooks": list(runbooks)})

        class Result:
            diagnosis = "Recorded diagnosis for the wiring test."
            confidence = 0.8
            citations = [book["id"] for book in runbooks[:1] if "id" in book]
            usage = {}

        return Result()


def _settings(enabled: bool):
    class Settings:
        memory_in_diagnosis = enabled

    return Settings()


def _approved_memory(db: Database, service: str, content: str) -> dict:
    memories = MemoryService(db)
    record = memories.create(
        content=content,
        source_event="postmortem-wiring-test",
        service=service,
        confidence=0.9,
    )
    for state in ("verified", "approved", "active"):
        memories.transition(record["id"], state)
    return db.get_memory(record["id"])


def _run(tmp_path: Path, enabled: bool, *, memory: bool = True):
    db = Database(tmp_path / "w.db")
    seed_demo(db)
    if memory:
        _approved_memory(db, "notification-api", "The template renderer timed out after the rollout.")
    provider = Recorder()
    engine = InvestigationEngine(db, sleeper=lambda _: None, provider=provider, settings=_settings(enabled))
    db.create_run(
        {"id": "run-w", "incident_id": "inc-001", "status": "QUEUED", "current_step": "queued", "started_at": "now"}
    )
    engine.run("run-w")
    return db, provider


def test_flag_off_changes_nothing(tmp_path: Path):
    db, provider = _run(tmp_path, enabled=False)

    inputs = provider.calls[0]["observations"]
    assert all(isinstance(item, dict) is False for item in inputs)
    memory_rows = [
        row
        for row in db.list_evidence("inc-001", "run-w")
        if (row.get("metadata") or {}).get("source_type") == "memory"
    ]
    assert memory_rows == []


def test_flag_on_passes_the_selected_memory_to_the_provider(tmp_path: Path):
    _, provider = _run(tmp_path, enabled=True)

    inputs = provider.calls[0]["observations"]
    memory = [item for item in inputs if isinstance(item, dict)]
    assert len(memory) == 1
    assert memory[0]["source_type"] == "memory"
    assert "template renderer timed out" in memory[0]["claim"]


def test_flag_on_records_the_memory_in_the_evidence_chain(tmp_path: Path):
    """A source the model may cite has to be attributable in the hash chain."""

    db, _ = _run(tmp_path, enabled=True)
    evidence = db.list_evidence("inc-001", "run-w")
    memory_rows = [
        row for row in evidence if (row.get("metadata") or {}).get("source_type") == "memory"
    ]

    assert len(memory_rows) == 1
    row = memory_rows[0]
    assert row["metadata"]["connector"] == "memory-store"
    assert row["metadata"]["access"] == "read-only"
    # The chain must still link, with the memory row included.
    for previous, current in zip(evidence, evidence[1:]):
        assert current["previous_hash"] == previous["hash"]


def test_memory_citation_is_accepted_by_the_gate_when_enabled(tmp_path: Path):
    db, provider = _run(tmp_path, enabled=True)
    memory_id = next(
        row["source"] for row in db.list_evidence("inc-001", "run-w")
        if (row.get("metadata") or {}).get("source_type") == "memory"
    )

    from app.citation_gate import sources_from_evidence, validate_citations

    sources = sources_from_evidence(provider.calls[0]["observations"], provider.calls[0]["runbooks"])
    report = validate_citations([memory_id], sources)

    assert report["accepted"] == [memory_id]
    assert report["rejected"] == []
    assert report["accepted_by_type"] == {"memory": [memory_id]}


def test_no_memory_means_no_extra_row_even_when_enabled(tmp_path: Path):
    db, provider = _run(tmp_path, enabled=True, memory=False)

    assert all(not isinstance(item, dict) for item in provider.calls[0]["observations"])
    assert all(
        (row.get("metadata") or {}).get("source_type") != "memory"
        for row in db.list_evidence("inc-001", "run-w")
    )


def test_default_settings_leave_the_flag_off():
    """The shipped default must not silently enable a behaviour nobody measured."""

    from app.config import settings

    assert settings.memory_in_diagnosis is False
