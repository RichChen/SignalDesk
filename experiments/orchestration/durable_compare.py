"""Compare explicit FSM and LangGraph under one durable contract.

Both adapters use the same typed state and SQLite checkpoint store. The graph
framework only changes dispatch; policy, checkpointing, idempotency, and fault
injection remain in this experiment.
"""

from __future__ import annotations

import copy
import inspect
import json
import sqlite3
import statistics
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, TypedDict


class InjectedCrash(RuntimeError):
    pass


class WorkflowState(TypedDict, total=False):
    run_id: str
    incident_id: str
    summary: str
    step: str
    status: str
    evidence: list[dict[str, str]]
    events: list[dict[str, Any]]
    diagnosis: str | None
    pending_action: str | None
    approved: bool | None
    side_effects: list[str]


class SQLiteCheckpointStore:
    """Common persistence layer used by both adapters."""

    def __init__(self, path: Path):
        self.path = path
        with self.connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS checkpoints "
                "(run_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, writes INTEGER NOT NULL)"
            )
            conn.commit()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path)
        try:
            yield conn
        finally:
            conn.close()

    def save(self, state: WorkflowState) -> None:
        payload = json.dumps(state, ensure_ascii=False, sort_keys=True)
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO checkpoints(run_id,state_json,writes) VALUES(?,?,1) "
                "ON CONFLICT(run_id) DO UPDATE SET state_json=excluded.state_json,"
                "writes=checkpoints.writes+1",
                (state["run_id"], payload),
            )
            conn.commit()

    def load(self, run_id: str) -> WorkflowState:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT state_json FROM checkpoints WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise KeyError(run_id)
        return json.loads(row[0])

    def writes(self, run_id: str) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT writes FROM checkpoints WHERE run_id = ?", (run_id,)
            ).fetchone()
        return int(row[0]) if row else 0


OBSERVATIONS = [
    {"source": "metrics", "citation": "metrics:http_5xx_rate:10m", "claim": "Error rate crossed the alert threshold"},
    {"source": "logs", "citation": "logs:upstream_timeout:184", "claim": "Template dependency requests are timing out"},
    {"source": "deploy", "citation": "deploy:notification-api:2026.11.07.3", "claim": "A rollout preceded the first symptom"},
]
STEPS = ("triage", "evidence", "verify", "synthesize", "approval")


def initial_state(run_id: str) -> WorkflowState:
    return {
        "run_id": run_id,
        "incident_id": "inc-durable-compare",
        "summary": "notification api error storm",
        "step": "triage",
        "status": "RUNNING",
        "evidence": [],
        "events": [],
        "diagnosis": None,
        "pending_action": None,
        "approved": None,
        "side_effects": [],
    }


def transition(state: WorkflowState) -> WorkflowState:
    """Apply exactly one node; the caller persists its result."""
    current = state["step"]
    next_state = copy.deepcopy(state)
    if current == "triage":
        next_state["events"].append({"step": current, "event": "normalized"})
        next_state["step"] = "evidence"
    elif current == "evidence":
        known = {item["citation"] for item in next_state["evidence"]}
        added = [item for item in OBSERVATIONS if item["citation"] not in known]
        next_state["evidence"].extend(added)
        next_state["events"].append(
            {"step": current, "event": "fan_out", "sources": [item["source"] for item in added]}
        )
        next_state["step"] = "verify"
    elif current == "verify":
        complete = len({item["source"] for item in next_state["evidence"]}) == 3
        next_state["events"].append({"step": current, "event": "evidence_check", "complete": complete})
        if not complete:
            next_state["status"] = "FAILED"
        else:
            next_state["step"] = "synthesize"
    elif current == "synthesize":
        next_state["diagnosis"] = "A dependency timeout was introduced or amplified by the latest rollout."
        next_state["events"].append({"step": current, "event": "diagnosis_ready"})
        next_state["step"] = "approval"
    elif current == "approval":
        next_state["pending_action"] = "pause_latest_rollout"
        if next_state["approved"] is None:
            next_state["status"] = "WAITING_APPROVAL"
            next_state["events"].append({"step": current, "event": "interrupt"})
        elif next_state["approved"]:
            if "pause_latest_rollout" not in next_state["side_effects"]:
                next_state["side_effects"].append("pause_latest_rollout")
            next_state["events"].append({"step": current, "event": "decision", "approved": True})
            next_state["status"] = "COMPLETED"
            next_state["step"] = "done"
        else:
            next_state["events"].append({"step": current, "event": "decision", "approved": False})
            next_state["status"] = "REJECTED"
            next_state["step"] = "done"
    else:
        raise ValueError(current)
    if next_state["status"] == "RUNNING":
        next_state["events"].append({"step": current, "event": "completed", "next": next_state["step"]})
    return next_state


def execute_fsm(store: SQLiteCheckpointStore, run_id: str, fail_at: str | None = None) -> WorkflowState:
    state = store.load(run_id)
    injected = False
    while state["status"] == "RUNNING":
        current = state["step"]
        state = transition(state)
        store.save(state)
        if fail_at == current and not injected:
            injected = True
            raise InjectedCrash(current)
    return state


def build_langgraph():
    from langgraph.graph import END, START, StateGraph

    def step_node(state: dict[str, Any]) -> dict[str, Any]:
        return transition(state)

    graph = StateGraph(dict)
    graph.add_node("step", step_node)
    graph.add_edge(START, "step")
    graph.add_edge("step", END)
    return graph.compile()


def execute_langgraph(store: SQLiteCheckpointStore, run_id: str, fail_at: str | None = None) -> WorkflowState:
    graph = build_langgraph()
    state = store.load(run_id)
    injected = False
    while state["status"] == "RUNNING":
        current = state["step"]
        state = graph.invoke(state)
        store.save(state)
        if fail_at == current and not injected:
            injected = True
            raise InjectedCrash(current)
    return state


def run_adapter(adapter: str, fail_at: str | None, duplicate_approval: bool = False) -> dict[str, Any]:
    with TemporaryDirectory() as temp:
        store = SQLiteCheckpointStore(Path(temp) / "checkpoints.db")
        run_id = f"{adapter}-{fail_at or 'normal'}"
        store.save(initial_state(run_id))
        crashed = False
        executor = execute_fsm if adapter == "fsm" else execute_langgraph
        try:
            executor(store, run_id, fail_at=fail_at)
        except InjectedCrash:
            crashed = True
        state = store.load(run_id)
        if state["status"] == "RUNNING":
            executor(store, run_id)
            state = store.load(run_id)
        if state["status"] == "WAITING_APPROVAL":
            state["approved"] = True
            state["status"] = "RUNNING"
            store.save(state)
            executor(store, run_id)
            state = store.load(run_id)
        if duplicate_approval:
            executor(store, run_id)
            state = store.load(run_id)
        return {
            "adapter": adapter,
            "fail_at": fail_at,
            "crashed": crashed,
            "status": state["status"],
            "evidence_count": len(state["evidence"]),
            "unique_citations": len({item["citation"] for item in state["evidence"]}),
            "side_effect_count": len(state["side_effects"]),
            "event_count": len(state["events"]),
            "checkpoint_writes": store.writes(run_id),
            "trace_complete": state["status"] == "COMPLETED" and len(state["evidence"]) == 3 and len(state["events"]) >= 10,
        }


def run() -> dict[str, Any]:
    fail_points = [None, *STEPS]
    try:
        import langgraph  # noqa: F401
        langgraph_available = True
    except ImportError:
        langgraph_available = False
    rows = [run_adapter("fsm", point, duplicate_approval=point is None) for point in fail_points]
    if langgraph_available:
        rows.extend(run_adapter("langgraph", point, duplicate_approval=point is None) for point in fail_points)
    summary: dict[str, Any] = {}
    for adapter in sorted({row["adapter"] for row in rows}):
        current = [row for row in rows if row["adapter"] == adapter]
        summary[adapter] = {
            "cases": len(current),
            "recovery_correctness": round(sum(row["status"] == "COMPLETED" for row in current) / len(current), 4),
            "duplicate_side_effect_cases": sum(row["side_effect_count"] != 1 for row in current),
            "trace_complete_rate": round(sum(row["trace_complete"] for row in current) / len(current), 4),
            "p50_checkpoint_writes": statistics.median(row["checkpoint_writes"] for row in current),
        }
    return {
        "langgraph_available": langgraph_available,
        "persistence": "sqlite-checkpoints-v1",
        "failure_points": fail_points,
        "rows": rows,
        "summary": summary,
        "implementation_lines": {
            "transition": len(inspect.getsource(transition).splitlines()),
            "langgraph_adapter": len(inspect.getsource(build_langgraph).splitlines()),
        },
    }


if __name__ == "__main__":
    output = run()
    path = Path(__file__).with_name("DURABLE_COMPARE_RESULTS.json")
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in output.items() if key != "rows"}, ensure_ascii=False, indent=2))
