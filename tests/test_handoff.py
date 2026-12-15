from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import action_executor, main
from app.db import Database
from app.demo import seed_demo
from app.investigator import InvestigationEngine
from app.model_provider import SynthesisResult
from app.tenancy import Principal
from app.trace_discovery import TraceDiscoveryRegistry


@pytest.fixture
def store(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "handoff.db")
    seed_demo(db)
    monkeypatch.setattr(main, "db", db)
    return db


def test_readonly_trace_lookup_is_deferred_shared_and_scoped(store, monkeypatch):
    run_id = InvestigationEngine(store, dispatch="queue").start("inc-001")["id"]
    registry = TraceDiscoveryRegistry()
    monkeypatch.setattr(main, "trace_discovery_registry", registry)
    started, finish = Event(), Event()
    calls = []

    def lookup():
        calls.append(1)
        started.set()
        assert finish.wait(10)
        return {"id": "sample", "selected_neighbor": "checkout"}

    registry.register(run_id, "inc-001", lookup)
    other_tenant = Principal(tenant_id="other", tenant_name="Other", key_id="viewer", role="viewer")
    before = main.get_run_handoff(run_id, principal=None)
    assert before["trace_discovery_available"] and "trace_discovery_result" not in before
    with pytest.raises(HTTPException) as rejected:
        main.get_run_trace_discovery(run_id, other_tenant)
    assert rejected.value.status_code == 404 and not calls
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(main.get_run_trace_discovery, run_id, None) for _ in range(2)]
        try:
            assert started.wait(10)
            assert "trace_discovery_result" not in main.get_run_handoff(run_id, principal=None)
        finally:
            finish.set()
        first, second = (request.result(timeout=10) for request in requests)
    assert first == second and calls == [1]
    after = main.get_run_handoff(run_id, principal=None)
    assert after.pop("trace_discovery_result") == first and after == before
    with pytest.raises(HTTPException) as rejected:
        main.get_run_trace_discovery(run_id, other_tenant)
    assert rejected.value.status_code == 404


def test_failed_trace_check_can_retry():
    registry = TraceDiscoveryRegistry()
    attempts = []

    def unavailable_once():
        if not attempts:
            attempts.append(1)
            raise OSError("temporarily unavailable")
        return {"selected_neighbor": None}

    registry.register("run", "incident", unavailable_once)
    with pytest.raises(OSError):
        registry.resolve("run", "incident")
    assert registry.handoff_fields("run", "incident") == {"trace_discovery_available": True}
    assert registry.resolve("run", "other-incident") is None
    assert registry.resolve("run", "incident")["discovery"] == {"selected_neighbor": None}


def test_handoff_shows_source_records_and_distinguishes_approval_from_execution(store):
    engine = InvestigationEngine(store, dispatch="queue", sleeper=lambda _: None)
    run_id = engine.start("inc-001")["id"]
    engine.run(run_id)
    client = TestClient(main.app)
    url = f"/api/runs/{run_id}/handoff"
    response = client.get(url)
    assert response.status_code == 200
    card = response.json()
    assert card["run_id"] == run_id
    assert card["status"] == "AWAITING_APPROVAL"
    assert card["diagnosis"] == store.get_run(run_id)["diagnosis"]
    assert card["abstention_reason"] is None
    observed = [r for r in store.list_evidence("inc-001", run_id) if r["source"] != "synthesis"]
    assert card["evidence"] == [
        {"id": r["id"], "source": r["source"], "connector": r["metadata"].get("connector"),
         "claim": r["claim"], "detail": r["detail"]}
        for r in observed
    ]
    assert card["candidates"] == []
    action = card["actions"][0]
    assert (action["risk"], action["approvals_required"], action["approvals_received"]) == ("high", 2, 0)
    assert action["status"] == "PENDING"
    assert action["execution_status"] is None

    action_id = action["id"]
    action_executor.record_approval(store, action_id=action_id, approver="alice")
    store.decide_action(action_id, "APPROVED")
    partial = client.get(url).json()
    assert partial["actions"][0]["approvals_received"] == 1
    assert partial["actions"][0]["execution_status"] is None
    assert "outstanding approvals" in partial["next_step"]
    action_executor.record_approval(store, action_id=action_id, approver="bob")
    action_executor.execute_action(store, action_id=action_id, executor=action_executor.SimulatedExecutor())
    complete = client.get(url).json()["actions"][0]
    assert (complete["approvals_received"], complete["execution_status"], complete["executor"]) == (2, "EXECUTED", "simulated")

    # An altered observation must never be presented as verified source material.
    store.execute("UPDATE evidence SET claim = ? WHERE id = ?", ("changed", observed[0]["id"]))
    assert client.get(url).status_code == 500


def test_abstention_without_evidence_or_snapshot_does_not_borrow_later_facts(store):
    store.execute(
        "INSERT INTO runs (id,incident_id,status,current_step,started_at,diagnosis) VALUES (?,?,?,?,?,?)",
        ("old", "inc-002", "ABSTAINED", "policy_gate", "now", "Unsubstantiated hypothesis"),
    )
    store.add_timeline("inc-002", "abstention", "Stopped", {"reason": "No accepted citation."}, "old")
    engine = InvestigationEngine(store, dispatch="queue", sleeper=lambda _: None)
    new = engine.start("inc-002")["id"]
    engine.run(new)
    card = main.get_run_handoff("old", principal=None)
    assert card["service"] is None and card["title"] is None
    assert card["diagnosis"] is None
    assert card["abstention_reason"] == "No accepted citation."
    assert card["evidence"] == card["candidates"] == card["actions"] == []
    assert "Collect service metrics" in card["next_step"]


@pytest.mark.parametrize("metadata", [
    {"candidate_services": [{"service": "cart", "metric": "latency"}, {"service": "db", "metric": "errors"}]},
    {"scores": {"db": {"score": 3, "metric": "errors"}, "cart": {"score": 5, "metric": "latency", "reference": 0, "observed": 0.133},
                "healthy": {"score": 0, "metric": "requests"}}},
])
def test_ambiguous_candidates_are_tied_to_a_single_window(store, metadata):
    engine = InvestigationEngine(store, dispatch="queue", sleeper=lambda _: None)
    run_id = engine.start("inc-002")["id"]
    incident = store.get_incident("inc-002")
    row, _ = engine._evidence(incident, run_id, "metrics:alert", "Metric shifts", "Alert window",
                              1.0, "GENESIS", metadata)
    store.update_run(run_id, status="ABSTAINED", current_step="policy_gate")
    card = main.get_run_handoff(run_id, principal=None)
    assert card["abstention_reason"] is None
    first, second = card["candidates"]
    assert (first["service"], second["service"]) == ("cart", "db")
    assert (first["metric"], second["metric"]) == ("latency", "errors")
    assert first["evidence_id"] == second["evidence_id"] == row["id"]
    if "scores" in metadata:
        assert (first["score"], first["reference"], first["observed"]) == (5, 0, 0.133)
        assert "reference" not in second
    else:
        assert "score" not in first
    assert "same requests through cart and db" in card["next_step"]
    assert card["evidence"][0]["detail"] == "Alert window"
    assert card["actions"] == []


def test_handoff_requires_the_same_tenant_and_permits_a_viewer(store):
    run = InvestigationEngine(store, dispatch="queue").start("inc-001")
    owner = store.get_incident("inc-001")["tenant_id"]
    viewer = Principal(tenant_id=owner, tenant_name="Owner", key_id="viewer", role="viewer")
    assert main.get_run_handoff(run["id"], principal=viewer)["status"] == "QUEUED"
    other = Principal(tenant_id="other", tenant_name="Other", key_id="other-viewer", role="viewer")
    with pytest.raises(HTTPException) as foreign:
        main.get_run_handoff(run["id"], principal=other)
    with pytest.raises(HTTPException) as missing:
        main.get_run_handoff("missing", principal=other)
    assert foreign.value.status_code == missing.value.status_code == 404
    assert foreign.value.detail == missing.value.detail == "run not found"


def test_recorded_abstention_explanation_reaches_the_operator(store):
    explanation = "The two observed shifts differ by only 1.03x; this rule requires 1.25x."

    class InsufficientEvidence:
        def synthesize(self, incident, observations, runbooks):
            return SynthesisResult(diagnosis="Insufficient evidence.", confidence=0.0,
                                   citations=[], abstention_detail=explanation)

    engine = InvestigationEngine(store, dispatch="queue", provider=InsufficientEvidence(), sleeper=lambda _: None)
    run = engine.start("inc-002")
    engine.run(run["id"])
    card = main.get_run_handoff(run["id"], principal=None)
    assert card["status"] == "ABSTAINED"
    assert card["diagnosis"] is None
    assert explanation in card["abstention_reason"]
    assert "no accepted citation" in card["abstention_reason"]
    assert not card["actions"]


def _direction_run(store, *, metric="cart_latency-90", observed=0.4):
    engine = InvestigationEngine(store, dispatch="queue", sleeper=lambda _: None)
    run_id = engine.start("inc-002")["id"]
    incident = store.get_incident("inc-002")
    basis, head = engine._evidence(
        incident, run_id, "metrics:early", "Observed latency", "Early window", 1.0,
        store.evidence_chain_head("inc-002"),
        {
            "direction_review": True, "window": "early", "connector": "recorded-test",
            "scores": {
                "cart": {"metric": metric, "reference": 0.8, "observed": observed, "score": 5},
                "db": {"metric": "db_latency-50", "reference": 0.2, "observed": 0.3, "score": 2},
            },
        },
    )
    store.update_run(run_id, status="ABSTAINED", current_step="policy_gate", diagnosis="Unverified")
    return engine, run_id, incident, basis, head


def _add_outcome_context(engine, incident, run_id, head, **metadata):
    return engine._evidence(
        incident, run_id, "metrics:followup", "Outcome check", "Read-only measurement", 1.0, head,
        {
            "window": "early", "basis_source": "metrics:early", "check": "outcome_context",
            "connector": "recorded-test", "access": "read-only", **metadata,
        },
    )


def test_direction_review_links_one_same_window_query_and_preserves_abstention(store):
    engine, run_id, incident, basis, head = _direction_run(store)
    reading = {"service": "cart", "metric": "cart_workload", "reference": 28, "observed": 0}
    _, head = _add_outcome_context(engine, incident, run_id, head, window="late", readings=[reading])
    _, head = _add_outcome_context(engine, incident, run_id, head, connector="unrelated", readings=[reading])
    row, head = _add_outcome_context(
        engine, incident, run_id, head,
        readings=[reading, {**reading, "observed": True}, {**reading, "service": "unrelated"}],
        missing=["per-candidate failure rates", "matched request traces"],
    )
    _add_outcome_context(engine, incident, run_id, head, readings=[{**reading, "observed": 700}])

    client = TestClient(main.app)
    response = client.get(f"/api/runs/{run_id}/handoff")
    assert response.status_code == 200
    card = response.json()
    review = card["direction_review"]
    assert card["status"] == "ABSTAINED"
    assert card["diagnosis"] is None
    assert card["actions"] == []
    assert (review["service"], review["metric"], review["direction"]) == ("cart", "cart_latency-90", "decreased")
    assert (review["reference"], review["observed"], review["evidence_id"]) == (0.8, 0.4, basis["id"])
    assert "recovery" in review["interpretation"] and "unconfirmed" in review["interpretation"]
    assert "failing before completion" in review["competing_explanation"]
    assert review["followup"] == {
        "status": "recorded", "evidence_id": row["id"], "readings": [reading],
        "missing": ["per-candidate failure rates", "matched request traces"],
    }
    assert {basis["id"], row["id"]} <= {evidence["id"] for evidence in card["evidence"]}
    assert review["next_step"] == card["next_step"]
    assert "total and failed ingress request counts for cart and db" in card["next_step"]


def test_direction_review_requests_a_trace_when_leading_error_metric_is_present(store):
    engine, run_id, incident, _, head = _direction_run(store)
    _add_outcome_context(
        engine, incident, run_id, head,
        readings=[{"service": "cart", "metric": "cart_error", "reference": 0, "observed": 0}],
    )
    card = main.get_run_handoff(run_id, principal=None)
    assert "one request trace through cart" in card["next_step"]


@pytest.mark.parametrize(
    ("metric", "observed", "expected"),
    [
        ("cart_latency-50", 1.1, "increased"),
        ("cart_latency-90", 0.8, "unchanged"),
        ("cart_latency-95", 0.4, None),
        ("other_latency-90", 0.4, None),
        ("cart_workload", 0.4, None),
        ("cart_latency-90", -0.4, None),
        ("cart_latency-90", False, None),
    ],
)
def test_direction_review_requires_a_supported_numeric_latency_reading(store, metric, observed, expected):
    _, run_id, _, _, _ = _direction_run(store, metric=metric, observed=observed)
    card = main.get_run_handoff(run_id, principal=None)
    if expected is None:
        assert "direction_review" not in card
    else:
        assert card["direction_review"]["direction"] == expected


def test_direction_review_distinguishes_an_unavailable_query_from_another_runs_query(store):
    engine, first, incident, _, head = _direction_run(store)
    later = engine.start("inc-002")["id"]
    _, head = _add_outcome_context(
        engine, incident, later, head,
        readings=[{"service": "cart", "metric": "cart_error", "reference": 0, "observed": 2}],
    )
    before = main.get_run_handoff(first, principal=None)["direction_review"]["followup"]
    assert before["status"] == "not_run"
    assert before["missing"] and not before["readings"] and "evidence_id" not in before

    row, _ = _add_outcome_context(engine, incident, first, head, readings=[], missing=["per-candidate failure rates"])
    after = main.get_run_handoff(first, principal=None)["direction_review"]["followup"]
    assert after == {
        "status": "unavailable", "evidence_id": row["id"], "readings": [],
        "missing": ["per-candidate failure rates"],
    }

