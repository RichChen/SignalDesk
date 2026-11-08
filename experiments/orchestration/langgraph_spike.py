"""Minimal LangGraph equivalent of the dependency-free FSM spike."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class GraphState(TypedDict, total=False):
    incident_id: str
    summary: str
    evidence: list[dict[str, str]]
    events: list[dict[str, Any]]
    diagnosis: str
    pending_action: str
    status: str


OBSERVATIONS = [
    {"source": "metrics", "claim": "Error rate crossed the alert threshold", "detail": "5xx=18% over 10 minutes", "citation": "metrics:http_5xx_rate:10m"},
    {"source": "logs", "claim": "Template dependency requests are timing out", "detail": "184 upstream timeout entries", "citation": "logs:upstream_timeout:184"},
    {"source": "deploy", "claim": "A rollout preceded the first symptom", "detail": "version 2026.11.07.3 deployed 7 minutes before alert", "citation": "deploy:notification-api:2026.11.07.3"},
]


def triage(state: GraphState) -> dict[str, Any]:
    return {"status": "RUNNING", "events": [*state.get("events", []), {"step": "triage", "event": "normalized", "severity": "SEV2"}]}


def evidence(state: GraphState) -> dict[str, Any]:
    known = {item["citation"] for item in state.get("evidence", [])}
    added = [item for item in OBSERVATIONS if item["citation"] not in known]
    return {"evidence": [*state.get("evidence", []), *added], "events": [*state.get("events", []), {"step": "evidence", "event": "fan_out", "sources": [item["source"] for item in added]}]}


def verify(state: GraphState) -> dict[str, Any]:
    complete = len({item["source"] for item in state.get("evidence", [])}) >= 3
    return {"events": [*state.get("events", []), {"step": "verify", "event": "evidence_check", "complete": complete, "count": len(state.get("evidence", []))}], "status": "RUNNING" if complete else "FAILED"}


def synthesize(state: GraphState) -> dict[str, Any]:
    return {"diagnosis": "A dependency timeout was introduced or amplified by the latest rollout.", "events": [*state.get("events", []), {"step": "synthesize", "event": "diagnosis_ready", "citations": [item["citation"] for item in state.get("evidence", [])]}]}


def approval(state: GraphState) -> dict[str, Any]:
    action = "pause_latest_rollout"
    decision = interrupt({"action": action, "reason": "medium-risk operational change"})
    approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
    return {"pending_action": action, "status": "COMPLETED" if approved else "REJECTED", "events": [*state.get("events", []), {"step": "approval", "event": "decision", "approved": approved}]}


def build_graph():
    graph = StateGraph(GraphState)
    graph.add_node("triage", triage)
    graph.add_node("evidence", evidence)
    graph.add_node("verify", verify)
    graph.add_node("synthesize", synthesize)
    graph.add_node("approval", approval)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", "evidence")
    graph.add_edge("evidence", "verify")
    graph.add_edge("verify", "synthesize")
    graph.add_edge("synthesize", "approval")
    graph.add_edge("approval", END)
    return graph.compile(checkpointer=InMemorySaver())


def run_spike() -> dict[str, Any]:
    graph = build_graph()
    config = {"configurable": {"thread_id": "langgraph-spike"}}
    first = graph.invoke({"incident_id": "inc-spike", "summary": "notification api error storm", "evidence": [], "events": []}, config)
    assert "__interrupt__" in first
    resumed = graph.invoke(Command(resume={"approved": True}), config)
    return {"status": resumed["status"], "evidence_count": len(resumed["evidence"]), "unique_citations": len({item["citation"] for item in resumed["evidence"]}), "event_count": len(resumed["events"]), "interrupt_payload": first["__interrupt__"][0].value}


if __name__ == "__main__":
    import json
    print(json.dumps(run_spike(), indent=2))

