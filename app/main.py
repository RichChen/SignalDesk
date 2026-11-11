from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import settings
from .agentops import ingest_agent_trace
from .db import Database, utc_now
from .demo import seed_demo
from .evidence_review import EvidenceReviewService
from .investigator import InvestigationEngine, RunAlreadyActive
from . import action_executor
from . import postmortem
from . import ratelimit
from . import tenancy
from .tenancy import Principal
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
engine = InvestigationEngine(
    db,
    provider=provider_from_settings(settings),
    settings=settings,
    dispatch=settings.dispatch,
)
workflow_adapter = build_workflow_adapter(settings, engine)
knowledge = A0RRFKnowledgeRetriever(db)
memories = MemoryService(db)
specialists = MultiSpecialistService(db)
evidence_reviews = EvidenceReviewService(db)

app = FastAPI(title="SignalDesk", version="0.1.0", description="Evidence-first incident response copilot")
app.add_middleware(
    CORSMiddleware,
    # Same-origin by default. The previous wildcard let any site on the internet read
    # authenticated responses, which becomes a real leak the moment auth is switched on.
    allow_origins=list(settings.cors_origins) or [],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization", "Idempotency-Key"],
)

# Limits are rebuilt when settings change (tests swap settings), so keep the factory separate
# from the instance.
def _build_limiters(current: Any) -> ratelimit.LimiterSet:
    return ratelimit.build(
        per_ip_capacity=current.rate_limit_per_ip,
        per_tenant_capacity=current.rate_limit_per_tenant,
        auth_failure_capacity=current.rate_limit_auth_failures,
        window_seconds=current.rate_limit_window_seconds,
    )


limiters = _build_limiters(settings)
_limiter_settings = settings


def _current_limiters() -> ratelimit.LimiterSet:
    """Return the limiters matching the live settings, rebuilding if they changed."""

    global limiters, _limiter_settings
    if _limiter_settings is not settings:
        limiters = _build_limiters(settings)
        _limiter_settings = settings
    return limiters


# Paths that must answer without a rate limit: a probe that gets 429 looks like an outage,
# and static assets are not a resource worth defending.
_RATE_LIMIT_EXEMPT = {"/", "/api/health"}
_RATE_LIMIT_EXEMPT_PREFIXES = ("/static/", "/docs", "/redoc", "/openapi.json", "/favicon")


@app.middleware("http")
async def rate_limit_by_ip(request: Any, call_next: Any):
    """Per-caller budget before any handler runs.

    This is the only layer that protects a deployment with auth off, and the only layer that
    stops a flood from reaching the database or a model call.
    """

    path = request.url.path
    if (
        not settings.rate_limit_enabled
        or path in _RATE_LIMIT_EXEMPT
        or path.startswith(_RATE_LIMIT_EXEMPT_PREFIXES)
    ):
        return await call_next(request)

    decision = _current_limiters().per_ip.take(
        ratelimit.client_ip(request, trust_forwarded=settings.trust_forwarded_for)
    )
    if not decision.allowed:
        return JSONResponse(
            status_code=429,
            content={"detail": "rate limit exceeded", "limit": decision.limit},
            headers=decision.headers,
        )
    response = await call_next(request)
    for name, value in decision.headers.items():
        response.headers.setdefault(name, value)
    return response


class IncidentIn(BaseModel):
    title: str
    service: str
    severity: str = Field(pattern=r"^SEV[1-4]$")
    summary: str
    source: str = "webhook"
    payload: dict[str, Any] = Field(default_factory=dict)


def _bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


def _principal_or_none(authorization: str | None) -> tenancy.Principal | None:
    """Resolve the caller, or ``None`` when auth is off.

    ``None`` means "the deployment did not ask for authentication", and every guard below
    then behaves as before. ``AuthError`` is raised only when auth **is** required, so the
    demo path cannot silently fall back to anonymous access.
    """

    if not settings.auth_required:
        return None
    return tenancy.authenticate(db, _bearer(authorization))


def current_principal(
    request: Request, authorization: str | None = Header(default=None)
) -> tenancy.Principal | None:
    """Resolve the caller, then apply the credential-level budgets.

    Two limits live here rather than in the middleware, because both need the identity that
    only this function can produce:

    * ``auth_failures`` counts *failures only* and is strict. Counting successes would let an
      attacker spend the budget on valid requests and never trip the brute-force limit.
    * ``per_tenant`` is keyed by the verified tenant id, so one tenant cannot exhaust the
      budget of another and a forged token cannot pick its bucket.
    """

    enabled = settings.rate_limit_enabled
    limiters_now = _current_limiters()
    ip = ratelimit.client_ip(request, trust_forwarded=settings.trust_forwarded_for)

    if enabled and settings.auth_required:
        # Refuse before spending a hash comparison when the failure budget is gone: the point
        # of a brute-force limit is to make each guess expensive, not to answer it cheaply.
        gate = limiters_now.auth_failures.peek(ip)
        if not gate.allowed:
            raise HTTPException(
                429,
                {"detail": "too many failed authentication attempts"},
                headers=gate.headers,
            )

    try:
        principal = _principal_or_none(authorization)
    except tenancy.AuthError as exc:
        if enabled and settings.auth_required:
            failure = limiters_now.auth_failures.take(ip)
            if not failure.allowed:
                raise HTTPException(
                    429,
                    {"detail": "too many failed authentication attempts"},
                    headers=failure.headers,
                )
        # ``WWW-Authenticate`` is what makes a browser or client retry with a credential.
        raise HTTPException(401, str(exc), headers={"WWW-Authenticate": "Bearer"})

    if enabled and principal is not None:
        budget = limiters_now.per_tenant.take(principal.tenant_id)
        if not budget.allowed:
            raise HTTPException(
                429,
                {"detail": "tenant rate limit exceeded", "limit": budget.limit},
                headers=budget.headers,
            )
    return principal


def _guard_incident(principal: tenancy.Principal | None, incident_id: str) -> dict[str, Any]:
    """Authorize one incident, or 404.

    A foreign id and a missing id get the same answer on purpose: a 403 would confirm that
    the id exists, which leaks across tenants even without returning the body.
    """

    incident = db.get_incident(incident_id)
    if incident is None:
        raise HTTPException(404, "incident not found")
    if principal is not None and str(incident.get("tenant_id")) != principal.tenant_id:
        raise HTTPException(404, "incident not found")
    return incident


def _guard_write(principal: tenancy.Principal | None) -> None:
    if principal is not None and not principal.can_write:
        raise HTTPException(403, "role does not permit writes")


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
def health() -> dict[str, Any]:
    """Liveness plus the deployment posture.

    The posture is reported on purpose. A deployment with auth and rate limiting off looks
    identical to a hardened one from the outside, so an operator — or a monitor — needs a way
    to see which mode it is in without reading the environment of the running process.
    """

    return {
        "status": "ok",
        "service": "signaldesk",
        "workflow_backend": workflow_adapter.backend,
        "dispatch": engine.dispatch,
        "auth_required": settings.auth_required,
        "rate_limit_enabled": settings.rate_limit_enabled,
        "memory_in_diagnosis": settings.memory_in_diagnosis,
        "action_execution": settings.action_execution_mode,
    }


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
def list_incidents(principal: Principal | None = Depends(current_principal)) -> list[dict[str, Any]]:
    """List incidents, scoped to the caller's tenant when auth is on.

    A list has no single resource to authorize, so this is the one read that filters in SQL
    rather than through ``_guard_incident``.
    """

    if principal is None:
        return db.list_incidents()
    return tenancy.tenant_incidents(db, principal)


@app.post("/api/incidents", status_code=201)
def create_incident(
    body: IncidentIn,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: Principal | None = Depends(current_principal),
) -> dict[str, Any]:
    """Open an incident, at most once per ``Idempotency-Key``.

    Without the header the behaviour is unchanged, because two identical alerts at
    different times are legitimately two incidents. With it, a retried delivery replays
    the first response instead of opening a second incident and a second evidence chain.
    """

    import uuid

    _guard_write(principal)
    payload = body.model_dump()

    def action() -> dict[str, Any]:
        incident = {"id": f"inc-{uuid.uuid4().hex[:10]}", **payload}
        if principal is not None:
            incident["tenant_id"] = principal.tenant_id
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
    principal: Principal | None = Depends(current_principal),
) -> dict[str, Any]:
    """Ingest a trace and open an incident on risk signals, at most once per key.

    A replayed trace previously produced a second incident with its own evidence chain
    and its own approval requests, which is the worst case for an operator: the same
    anomaly appears as two events.
    """

    _guard_write(principal)
    payload = body.model_dump()

    def action() -> dict[str, Any]:
        result = ingest_agent_trace(db, payload)
        # Stamp the incident this trace created, or the row would be invisible to the
        # tenant that sent it and visible to nobody.
        if principal is not None and result.get("incident_id"):
            db.update_incident(result["incident_id"], tenant_id=principal.tenant_id)
        return result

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
def search_knowledge(
    q: str,
    service: str | None = None,
    limit: int = 3,
    principal: Principal | None = Depends(current_principal),
) -> dict[str, Any]:
    if not q.strip():
        raise HTTPException(400, "q must not be empty")
    if not 1 <= limit <= 20:
        raise HTTPException(400, "limit must be between 1 and 20")
    return {"query": q, "service": service, "retrieval": "a0-rrf/tfidf-fallback", "results": knowledge.search(q, service, limit)}


@app.post("/api/memories", status_code=201)
def create_memory(
    body: MemoryIn, principal: Principal | None = Depends(current_principal)
) -> dict[str, Any]:
    _guard_write(principal)
    payload = body.model_dump()
    if principal is not None:
        payload["tenant_id"] = principal.tenant_id
    try:
        return memories.create(**payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/memories/assess")
def assess_memories(
    body: MemoryAssessmentIn, principal: Principal | None = Depends(current_principal)
) -> dict[str, Any]:
    """Run the opt-in deterministic contradiction/confidence safety gate."""
    try:
        return memories.assess_key(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/memories")
def list_memories(
    status: str | None = None,
    service: str | None = None,
    principal: Principal | None = Depends(current_principal),
) -> list[dict[str, Any]]:
    try:
        return memories.list(status=status, service=service)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/memories/{memory_id}/transition")
def transition_memory(
    memory_id: str,
    body: MemoryTransitionIn,
    principal: Principal | None = Depends(current_principal),
) -> dict[str, Any]:
    _guard_write(principal)
    try:
        return memories.transition(memory_id, body.status)
    except KeyError:
        raise HTTPException(404, "memory not found")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/incidents/{incident_id}")
def get_incident(
    incident_id: str, principal: Principal | None = Depends(current_principal)
) -> dict[str, Any]:
    incident = _guard_incident(principal, incident_id)
    incident["runs"] = db.list_runs(incident_id)
    incident["timeline"] = db.list_timeline(incident_id)
    incident["evidence"] = db.list_evidence(incident_id)
    incident["actions"] = db.list_actions(incident_id)
    return incident


@app.get("/api/incidents/{incident_id}/evidence/review")
def review_evidence(
    incident_id: str,
    run_id: str | None = None,
    principal: Principal | None = Depends(current_principal),
) -> dict[str, Any]:
    _guard_incident(principal, incident_id)
    if run_id:
        run = db.get_run(run_id)
        if not run or run["incident_id"] != incident_id:
            raise HTTPException(404, "run not found")
    return evidence_reviews.review(incident_id, run_id)


@app.get("/api/incidents/{incident_id}/evidence/verify")
def verify_evidence(
    incident_id: str, principal: Principal | None = Depends(current_principal)
) -> dict[str, Any]:
    _guard_incident(principal, incident_id)
    return db.verify_evidence_chain(incident_id)


@app.get("/api/incidents/{incident_id}/postmortem")
def get_postmortem(
    incident_id: str,
    run_id: str | None = None,
    format: str = "json",
    principal: Principal | None = Depends(current_principal),
) -> Any:
    """Generate a postmortem from the frozen timeline and hash chain.

    No model call: the report is derived from rows already in the database, so it cannot drift
    from the record. ``format=md`` returns the human-readable rendering; the JSON form carries
    the same content plus the per-finding verification state.
    """

    _guard_incident(principal, incident_id)
    if run_id:
        run = db.get_run(run_id)
        if not run or run["incident_id"] != incident_id:
            raise HTTPException(404, "run not found")
    report = postmortem.generate(db, incident_id, run_id)
    problems = postmortem.verify(report, db, incident_id)
    if problems:
        # A structurally broken report must not be served as if it were sound.
        raise HTTPException(
            500,
            {"detail": "postmortem failed self-verification", "problems": problems[:10]},
        )
    if format in {"md", "markdown"}:
        return PlainTextResponse(postmortem.render_markdown(report))
    return {**report, "verification": {"ok": True, "problems": []}}


@app.post("/api/incidents/{incident_id}/investigate")
def investigate(
    incident_id: str,
    background_tasks: BackgroundTasks,
    principal: Principal | None = Depends(current_principal),
) -> dict[str, Any]:
    _guard_write(principal)
    _guard_incident(principal, incident_id)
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
def queue_health(principal: Principal | None = Depends(current_principal)) -> dict[str, Any]:
    """Queue depth by state, plus a warning when runs are rotting.

    ``processing`` rows with an expired lease mean a worker died; they are recoverable with
    ``python -m app.worker --recover``. Surfacing the count is the difference between an
    operator noticing a dead worker and a run silently never finishing.

    Queue depth is deployment-wide, not per tenant, so it is admin-only when auth is on: an
    ordinary tenant should not learn how busy everybody else is.
    """

    if principal is not None and not principal.is_admin:
        raise HTTPException(403, "admin role required")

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
def investigate_specialists(
    incident_id: str, principal: Principal | None = Depends(current_principal)
) -> dict[str, Any]:
    _guard_write(principal)
    _guard_incident(principal, incident_id)
    try:
        return specialists.run(incident_id)
    except KeyError:
        raise HTTPException(404, "incident not found")


@app.get("/api/runs/{run_id}")
def get_run(run_id: str, principal: Principal | None = Depends(current_principal)) -> dict[str, Any]:
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    # A run is reachable only through its incident, so the tenant check is on the incident.
    _guard_incident(principal, run["incident_id"])
    run["timeline"] = db.list_timeline(run["incident_id"], run_id)
    run["evidence"] = db.list_evidence(run["incident_id"], run_id)
    return run


@app.get("/api/runs/{run_id}/events")
async def run_events(
    run_id: str, principal: Principal | None = Depends(current_principal)
) -> StreamingResponse:
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    _guard_incident(principal, run["incident_id"])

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
def approve_action(
    action_id: str, principal: Principal | None = Depends(current_principal)
) -> dict[str, Any]:
    _guard_write(principal)
    action = db.get_action(action_id)
    if not action:
        raise HTTPException(404, "action not found")
    # Approving is the highest-risk write in the product, so the tenant check comes before
    # the state change, not after.
    _guard_incident(principal, action["incident_id"])

    # Record *who* approved, not just that it was approved: the two-person rule for a
    # high-risk action is only checkable if approvals are rows. The window starts now, so a
    # lapsed approval can be refreshed by approving again.
    approver = principal.key_id if principal is not None else "local-operator"
    approval = action_executor.record_approval(
        db,
        action_id=action_id,
        approver=approver,
        ttl_seconds=settings.approval_ttl_seconds,
    )
    action = db.decide_action(action_id, "APPROVED")

    execution = None
    deferred: str | None = None
    if settings.action_execution_mode in {"simulate", "simulated"}:
        try:
            execution = action_executor.execute_action(
                db,
                action_id=action_id,
                executor=action_executor.SimulatedExecutor(),
                approval_ttl_seconds=settings.approval_ttl_seconds,
            )
        except action_executor.ActionRefused as exc:
            # Refusing here is normal and informative: "needs one more approval". The approval
            # itself already succeeded and stays recorded.
            deferred = str(exc)
            db.add_timeline(
                action["incident_id"],
                "action",
                f"Approval recorded; execution deferred: {exc}",
                {"action_id": action_id, "reason": str(exc)},
                action.get("run_id"),
            )
        else:
            db.add_timeline(
                action["incident_id"],
                "action",
                f"Executed (simulated): {action['label']}.",
                {
                    "action_id": action_id,
                    "execution_state": execution["state"],
                    "executor": execution["executor"],
                },
                action.get("run_id"),
            )
            action = db.get_action(action_id) or action
    else:
        db.add_timeline(
            action["incident_id"],
            "action",
            f"Approved: {action['label']}. Execution is disabled (SIGNALDESK_ACTION_EXECUTION=off).",
            {"action_id": action_id, "mode": "recorded-only"},
            action.get("run_id"),
        )

    if action.get("run_id"):
        state = action_executor.execution_state_label(execution)
        if deferred:
            state = "deferred"
        reward, basis = action_executor.terminal_reward(decision="approved", execution=state)
        engine.decision_logger.close_for_run(
            action["run_id"],
            reward=reward,
            outcome={
                "phase": "execution" if execution else ("deferred" if deferred else "approval"),
                "status": action.get("status"),
                "human_decision": "approved",
                "action_id": action_id,
                "execution": state,
                "reward_basis": basis,
                "simulated": True,
            },
            # A deferred approval is a real intermediate state, not a terminal one: the action's
            # fate is unknown until the second approver arrives. Freezing a reward here would
            # record a number that describes nothing.
            terminal=not deferred,
        )
    return {
        **action,
        "execution": execution,
        "approval_expires_at": approval["expires_at"],
        **({"deferred": deferred} if deferred else {}),
    }


@app.post("/api/actions/{action_id}/execute")
def execute_action_endpoint(
    action_id: str, principal: Principal | None = Depends(current_principal)
) -> dict[str, Any]:
    """Retry execution of an already-approved action.

    Exists because execution can legitimately be deferred (a high-risk action waiting for a
    second approver). Re-running it is safe: ``execute_action`` replays rather than repeats.
    """

    _guard_write(principal)
    action = db.get_action(action_id)
    if not action:
        raise HTTPException(404, "action not found")
    _guard_incident(principal, action["incident_id"])
    if settings.action_execution_mode not in {"simulate", "simulated"}:
        raise HTTPException(409, "action execution is disabled (SIGNALDESK_ACTION_EXECUTION=off)")
    try:
        execution = action_executor.execute_action(
            db,
            action_id=action_id,
            executor=action_executor.SimulatedExecutor(),
            approval_ttl_seconds=settings.approval_ttl_seconds,
        )
    except action_executor.ActionRefused as exc:
        raise HTTPException(409, str(exc))
    db.add_timeline(
        action["incident_id"],
        "action",
        f"Executed (simulated): {action['label']}.",
        {"action_id": action_id, "execution_state": execution["state"]},
        action.get("run_id"),
    )
    # Close the decision that a deferral left open. Without this, an action that waited for a
    # second approver would keep its policy decision non-terminal forever, and the observation
    # that produced it would never receive a reward.
    if action.get("run_id"):
        reward, basis = action_executor.terminal_reward(
            decision="approved", execution=action_executor.execution_state_label(execution)
        )
        engine.decision_logger.close_for_run(
            action["run_id"],
            reward=reward,
            outcome={
                "phase": "execution",
                "status": (db.get_action(action_id) or action).get("status"),
                "human_decision": "approved",
                "action_id": action_id,
                "execution": action_executor.execution_state_label(execution),
                "reward_basis": basis,
                "simulated": True,
            },
        )
    return execution


@app.post("/api/actions/{action_id}/rollback")
def rollback_action_endpoint(
    action_id: str, principal: Principal | None = Depends(current_principal)
) -> dict[str, Any]:
    """Undo an executed action. Refused for anything that never ran."""

    _guard_write(principal)
    action = db.get_action(action_id)
    if not action:
        raise HTTPException(404, "action not found")
    _guard_incident(principal, action["incident_id"])
    try:
        execution = action_executor.rollback_action(
            db, action_id=action_id, executor=action_executor.SimulatedExecutor()
        )
    except action_executor.ActionRefused as exc:
        raise HTTPException(409, str(exc))
    db.add_timeline(
        action["incident_id"],
        "action",
        f"Rolled back (simulated): {action['label']}.",
        {"action_id": action_id, "execution_state": execution["state"]},
        action.get("run_id"),
    )
    # A rollback changes the action's fate, so the reward recorded for "executed" is no longer
    # true. This is a revision, not a close: it must name why, and it overwrites a terminal
    # decision only through this explicit path.
    if action.get("run_id"):
        reward, basis = action_executor.terminal_reward(decision="approved", execution="rolled_back")
        engine.decision_logger.revise_for_run(
            action["run_id"],
            reward=reward,
            outcome={
                "phase": "rollback",
                "status": (db.get_action(action_id) or action).get("status"),
                "human_decision": "approved",
                "action_id": action_id,
                "execution": "rolled_back",
                "reward_basis": basis,
                "simulated": True,
            },
            reason=f"action {action_id} was rolled back after execution",
        )
    return execution


@app.post("/api/actions/{action_id}/reject")
def reject_action(
    action_id: str, principal: Principal | None = Depends(current_principal)
) -> dict[str, Any]:
    _guard_write(principal)
    action = db.get_action(action_id)
    if not action:
        raise HTTPException(404, "action not found")
    _guard_incident(principal, action["incident_id"])
    action = db.decide_action(action_id, "REJECTED")
    db.add_timeline(action["incident_id"], "action", f"Rejected: {action['label']}.", {"action_id": action_id}, action.get("run_id"))
    if action.get("run_id"):
        reward, basis = action_executor.terminal_reward(decision="rejected", execution=None)
        engine.decision_logger.close_for_run(
            action["run_id"],
            reward=reward,
            outcome={
                "phase": "approval",
                "status": "REJECTED",
                "human_decision": "rejected",
                "action_id": action_id,
                "execution": "not_requested",
                "reward_basis": basis,
            },
        )
    return action


# Keep the UI dependency-free: the same files can be opened directly or served by FastAPI.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

