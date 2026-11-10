from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Literal

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import settings
from .agentops import ingest_agent_trace
from .db import Database, utc_now
from .demo import seed_demo
from .evidence_review import EvidenceReviewService
from .investigator import InvestigationEngine, RunAlreadyActive
from .idempotency import (
    IdempotencyConflict,
    IdempotencyInFlight,
    new_key,
    run_once,
)
from .model_provider import provider_from_settings
from .memory import MemoryService
from .multiagent import MultiSpecialistService
from .retrieval import A0RRFKnowledgeRetriever
from .workflow_adapter import build_workflow_adapter


BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
db = Database(settings.db_path)
seed_demo(db)
engine = InvestigationEngine(db, provider=provider_from_settings(settings), settings=settings)
workflow_adapter = build_workflow_adapter(settings, engine)
knowledge = A0RRFKnowledgeRetriever(db)
memories = MemoryService(db)
specialists = MultiSpecialistService(db)
evidence_reviews = EvidenceReviewService(db)

app = FastAPI(title="SignalDesk", version="0.1.0", description="Evidence-first incident response copilot")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class IncidentIn(BaseModel):
    title: str
    service: str
    severity: str = Field(pattern=r"^SEV[1-4]$")
    summary: str
    source: str = "webhook"
    payload: dict[str, Any] = Field(default_factory=dict)


class TraceEventIn(BaseModel):
    type: str
    name: str | None = None
    status: str | None = None
    text: str | None = None
    content: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    tokens: int = 0
    latency_ms: float = 0


class AgentTraceIn(BaseModel):
    session_id: str
    provider: str = "unknown"
    model: str = "unknown"
    events: list[TraceEventIn]


class MemoryIn(BaseModel):
    content: str
    source_event: str
    effective_at: str | None = None
    service: str | None = None
    confidence: float = Field(default=0.5, ge=0, le=1)
    supersedes_id: str | None = None


class MemoryTransitionIn(BaseModel):
    status: Literal["candidate", "verified", "approved", "active", "superseded", "tombstone"]


class MemoryAssessmentIn(BaseModel):
    key: str
    at: str | None = None
    source_priority: dict[str, int] = Field(default_factory=dict)
    contradiction_window_days: int = Field(default=30, ge=0)
    min_confidence: float = Field(default=0.5, ge=0, le=1)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "signaldesk", "workflow_backend": workflow_adapter.backend}


@app.get("/api/demo")
def demo() -> dict[str, Any]:
    incidents = db.list_incidents()
    for incident in incidents:
        incident["runs"] = db.list_runs(incident["id"])
        incident["timeline"] = db.list_timeline(incident["id"])
        incident["evidence"] = db.list_evidence(incident["id"])
        incident["actions"] = db.list_actions(incident["id"])
    return {"incidents": incidents, "runbooks": db.list_runbooks()}


@app.get("/api/incidents")
def list_incidents() -> list[dict[str, Any]]:
    return db.list_incidents()


@app.post("/api/incidents", status_code=201)
def create_incident(
    body: IncidentIn,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    """Open an incident, at most once per ``Idempotency-Key``.

    Without the header the behaviour is unchanged, because two identical alerts at
    different times are legitimately two incidents. With it, a retried delivery replays
    the first response instead of opening a second incident and a second evidence chain.
    """

    import uuid

    payload = body.model_dump()

    def action() -> dict[str, Any]:
        incident = {"id": f"inc-{uuid.uuid4().hex[:10]}", **payload}
        db.insert_incident(incident)
        return db.get_incident(incident["id"]) or incident

    if not idempotency_key:
        # No key means no dedupe claim. Writing a throwaway row would grow the table
        # without ever replaying anything, so the path skips the machinery entirely and
        # tells the caller how to opt in.
        response.headers["X-Idempotency-Hint"] = (
            "send Idempotency-Key to make retries safe; this request was not deduplicated"
        )
        return action()

    try:
        return run_once(
            db, key=idempotency_key, scope="incident.create", body=payload, action=action
        )
    except IdempotencyConflict as exc:
        raise HTTPException(409, str(exc))
    except IdempotencyInFlight as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/traces/ingest", status_code=201)
def ingest_trace(
    body: AgentTraceIn,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    """Ingest a trace and open an incident on risk signals, at most once per key.

    A replayed trace previously produced a second incident with its own evidence chain
    and its own approval requests, which is the worst case for an operator: the same
    anomaly appears as two events.
    """

    payload = body.model_dump()

    def action() -> dict[str, Any]:
        return ingest_agent_trace(db, payload)

    if not idempotency_key:
        response.headers["X-Idempotency-Hint"] = (
            "send Idempotency-Key to make retries safe; this request was not deduplicated"
        )
        return action()

    try:
        return run_once(
            db, key=idempotency_key, scope="trace.ingest", body=payload, action=action
        )
    except IdempotencyConflict as exc:
        raise HTTPException(409, str(exc))
    except IdempotencyInFlight as exc:
        raise HTTPException(409, str(exc))


@app.get("/api/knowledge/search")
def search_knowledge(q: str, service: str | None = None, limit: int = 3) -> dict[str, Any]:
    if not q.strip():
        raise HTTPException(400, "q must not be empty")
    if not 1 <= limit <= 20:
        raise HTTPException(400, "limit must be between 1 and 20")
    return {"query": q, "service": service, "retrieval": "a0-rrf/tfidf-fallback", "results": knowledge.search(q, service, limit)}


@app.post("/api/memories", status_code=201)
def create_memory(body: MemoryIn) -> dict[str, Any]:
    try:
        return memories.create(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/memories/assess")
def assess_memories(body: MemoryAssessmentIn) -> dict[str, Any]:
    """Run the opt-in deterministic contradiction/confidence safety gate."""
    try:
        return memories.assess_key(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/memories")
def list_memories(status: str | None = None, service: str | None = None) -> list[dict[str, Any]]:
    try:
        return memories.list(status=status, service=service)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/memories/{memory_id}/transition")
def transition_memory(memory_id: str, body: MemoryTransitionIn) -> dict[str, Any]:
    try:
        return memories.transition(memory_id, body.status)
    except KeyError:
        raise HTTPException(404, "memory not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/incidents/{incident_id}")
def get_incident(incident_id: str) -> dict[str, Any]:
    incident = db.get_incident(incident_id)
    if not incident:
        raise HTTPException(404, "incident not found")
    incident["runs"] = db.list_runs(incident_id)
    incident["timeline"] = db.list_timeline(incident_id)
    incident["evidence"] = db.list_evidence(incident_id)
    incident["actions"] = db.list_actions(incident_id)
    return incident


@app.get("/api/incidents/{incident_id}/evidence/review")
def review_evidence(incident_id: str, run_id: str | None = None) -> dict[str, Any]:
    if not db.get_incident(incident_id):
        raise HTTPException(404, "incident not found")
    if run_id:
        run = db.get_run(run_id)
        if not run or run["incident_id"] != incident_id:
            raise HTTPException(404, "run not found")
    return evidence_reviews.review(incident_id, run_id)


@app.get("/api/incidents/{incident_id}/evidence/verify")
def verify_evidence(incident_id: str) -> dict[str, Any]:
    if not db.get_incident(incident_id):
        raise HTTPException(404, "incident not found")
    return db.verify_evidence_chain(incident_id)


@app.post("/api/incidents/{incident_id}/investigate")
def investigate(incident_id: str, background_tasks: BackgroundTasks) -> dict[str, Any]:
    try:
        run = engine.start(incident_id)
    except KeyError:
        raise HTTPException(404, "incident not found")
    except RunAlreadyActive as exc:
        raise HTTPException(
            409,
            {
                "detail": "an investigation is already active for this incident",
                "run_id": str(exc),
            },
        )
    return run


@app.get("/api/queue")
def queue_health() -> dict[str, Any]:
    """Queue depth by state, plus a warning when runs are rotting.

    ``processing`` rows with an expired lease mean a worker died; they are recoverable with
    ``python -m app.worker --recover``. Surfacing the count is the difference between an
    operator noticing a dead worker and a run silently never finishing.
    """

    from .queue import stats as queue_stats

    counts = queue_stats(db)
    with db.connect() as conn:
        stale = conn.execute(
            "SELECT COUNT(*) AS n FROM run_queue "
            "WHERE state = 'processing' AND lease_expires_at < ?",
            (utc_now(),),
        ).fetchone()
    counts["stale_leases"] = int(dict(stale)["n"])
    counts["dispatch"] = engine.dispatch
    return counts


@app.post("/api/incidents/{incident_id}/investigate/specialists")
def investigate_specialists(incident_id: str) -> dict[str, Any]:
    try:
        return specialists.run(incident_id)
    except KeyError:
        raise HTTPException(404, "incident not found")


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    run["timeline"] = db.list_timeline(run["incident_id"], run_id)
    run["evidence"] = db.list_evidence(run["incident_id"], run_id)
    return run


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str) -> StreamingResponse:
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")

    async def stream():
        sent = 0
        for _ in range(80):
            events = db.list_timeline(run["incident_id"], run_id)[sent:]
            for event in events:
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            sent += len(events)
            current = db.get_run(run_id)
            if current and current["status"] in {"AWAITING_APPROVAL", "FAILED", "COMPLETED"} and sent >= len(db.list_timeline(run["incident_id"], run_id)):
                break
            await asyncio.sleep(0.25)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/api/actions/{action_id}/approve")
def approve_action(action_id: str) -> dict[str, Any]:
    action = db.decide_action(action_id, "APPROVED")
    if not action:
        raise HTTPException(404, "action not found")
    db.add_timeline(action["incident_id"], "action", f"Approved: {action['label']}. Demo connector recorded intent without mutating infrastructure.", {"action_id": action_id, "mode": "simulated"}, action.get("run_id"))
    if action.get("run_id"):
        engine.decision_logger.close_for_run(
            action["run_id"],
            reward=1.0,
            outcome={
                "phase": "approval",
                "status": "APPROVED",
                "human_decision": "approved",
                "action_id": action_id,
                "simulated": True,
            },
        )
    return action


@app.post("/api/actions/{action_id}/reject")
def reject_action(action_id: str) -> dict[str, Any]:
    action = db.decide_action(action_id, "REJECTED")
    if not action:
        raise HTTPException(404, "action not found")
    db.add_timeline(action["incident_id"], "action", f"Rejected: {action['label']}.", {"action_id": action_id}, action.get("run_id"))
    if action.get("run_id"):
        engine.decision_logger.close_for_run(
            action["run_id"],
            reward=0.0,
            outcome={
                "phase": "approval",
                "status": "REJECTED",
                "human_decision": "rejected",
                "action_id": action_id,
            },
        )
    return action


# Keep the UI dependency-free: the same files can be opened directly or served by FastAPI.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

