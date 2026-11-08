from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import Any, Protocol


class WorkflowUnavailable(RuntimeError):
    """Raised when the optional durable workflow backend cannot be used."""


class WorkflowAdapter(Protocol):
    backend: str

    def start_sync(self, incident_id: str) -> dict[str, Any]: ...

    def pause_sync(self, workflow_id: str) -> dict[str, Any]: ...

    def resume_sync(self, workflow_id: str) -> dict[str, Any]: ...

    def approve_sync(self, workflow_id: str, action_id: str) -> dict[str, Any]: ...


@dataclass
class InProcessWorkflowAdapter:
    """Default adapter preserving the offline demo behavior."""

    engine: Any
    backend: str = "inprocess"

    def start_sync(self, incident_id: str) -> dict[str, Any]:
        return self.engine.start(incident_id)

    def pause_sync(self, workflow_id: str) -> dict[str, Any]:
        return {"workflow_id": workflow_id, "status": "pause_requested", "backend": self.backend}

    def resume_sync(self, workflow_id: str) -> dict[str, Any]:
        return {"workflow_id": workflow_id, "status": "resume_requested", "backend": self.backend}

    def approve_sync(self, workflow_id: str, action_id: str) -> dict[str, Any]:
        return {"workflow_id": workflow_id, "action_id": action_id, "status": "approval_recorded", "backend": self.backend}


@dataclass
class FallbackWorkflowAdapter:
    """Try Temporal when configured, then preserve the offline workflow contract."""

    primary: WorkflowAdapter
    fallback: InProcessWorkflowAdapter
    backend: str = "temporal-with-inprocess-fallback"
    last_error: str | None = None

    def _call(self, method: str, *args: Any) -> dict[str, Any]:
        try:
            return getattr(self.primary, method)(*args)
        except (WorkflowUnavailable, OSError, TimeoutError) as exc:
            self.last_error = str(exc)
            result = getattr(self.fallback, method)(*args)
            result["fallback_reason"] = self.last_error
            return result

    def start_sync(self, incident_id: str) -> dict[str, Any]:
        return self._call("start_sync", incident_id)

    def pause_sync(self, workflow_id: str) -> dict[str, Any]:
        return self._call("pause_sync", workflow_id)

    def resume_sync(self, workflow_id: str) -> dict[str, Any]:
        return self._call("resume_sync", workflow_id)

    def approve_sync(self, workflow_id: str, action_id: str) -> dict[str, Any]:
        return self._call("approve_sync", workflow_id, action_id)


def _temporal_workflow_class():
    try:
        from temporalio import workflow
    except ModuleNotFoundError as exc:  # pragma: no cover - depends on optional extra
        raise WorkflowUnavailable("Temporal backend requires: pip install -e '.[temporal]'") from exc

    with workflow.unsafe.imports_passed_through():

        @workflow.defn(name="SignalDeskInvestigation")
        class SignalDeskInvestigation:
            def __init__(self) -> None:
                self.state = "RUNNING"
                self.action_id: str | None = None

            @workflow.run
            async def run(self, incident_id: str) -> dict[str, Any]:
                await workflow.wait_condition(lambda: self.state in {"PAUSED", "APPROVED", "REJECTED"})
                return {"incident_id": incident_id, "status": self.state, "action_id": self.action_id}

            @workflow.signal
            async def pause(self) -> None:
                self.state = "PAUSED"

            @workflow.signal
            async def resume(self) -> None:
                self.state = "RUNNING"

            @workflow.signal
            async def approve(self, action_id: str) -> None:
                self.action_id = action_id
                self.state = "APPROVED"

            @workflow.signal
            async def reject(self, action_id: str) -> None:
                self.action_id = action_id
                self.state = "REJECTED"

    return SignalDeskInvestigation


@dataclass
class TemporalWorkflowAdapter:
    """Optional Temporal client; importing temporalio is deferred until connect."""

    target: str = "127.0.0.1:7233"
    namespace: str = "default"
    task_queue: str = "signaldsk"
    backend: str = "temporal"
    _client: Any = None

    async def connect(self) -> None:
        try:
            from temporalio.client import Client
        except ModuleNotFoundError as exc:  # pragma: no cover - optional dependency
            raise WorkflowUnavailable("Temporal backend requires: pip install -e '.[temporal]'") from exc
        try:
            self._client = await Client.connect(self.target, namespace=self.namespace)
        except Exception as exc:  # pragma: no cover - depends on external server
            raise WorkflowUnavailable(f"Temporal server unavailable at {self.target}: {exc}") from exc

    def _require_client(self) -> Any:
        if self._client is None:
            raise WorkflowUnavailable("Temporal adapter is not connected; call await connect() first")
        return self._client

    async def start(self, incident_id: str) -> dict[str, Any]:
        client = self._require_client()
        workflow_class = _temporal_workflow_class()
        workflow_id = f"signaldsk-{incident_id}-{uuid.uuid4().hex[:8]}"
        handle = await client.start_workflow(workflow_class.run, incident_id, id=workflow_id, task_queue=self.task_queue)
        return {"workflow_id": handle.id, "incident_id": incident_id, "status": "RUNNING", "backend": self.backend}

    async def signal(self, workflow_id: str, method: str, *args: Any) -> dict[str, Any]:
        handle = self._require_client().get_workflow_handle(workflow_id)
        await handle.signal(method, *args)
        return {"workflow_id": workflow_id, "status": f"{method}_sent", "backend": self.backend}

    def start_sync(self, incident_id: str) -> dict[str, Any]:
        return asyncio.run(self.start(incident_id))

    def pause_sync(self, workflow_id: str) -> dict[str, Any]:
        return asyncio.run(self.signal(workflow_id, "pause"))

    def resume_sync(self, workflow_id: str) -> dict[str, Any]:
        return asyncio.run(self.signal(workflow_id, "resume"))

    def approve_sync(self, workflow_id: str, action_id: str) -> dict[str, Any]:
        return asyncio.run(self.signal(workflow_id, "approve", action_id))


def build_workflow_adapter(settings: Any, engine: Any) -> WorkflowAdapter:
    if settings.workflow_backend == "temporal":
        fallback = InProcessWorkflowAdapter(engine)
        primary = TemporalWorkflowAdapter(
            target=settings.temporal_target,
            namespace=settings.temporal_namespace,
            task_queue=settings.temporal_task_queue,
        )
        return FallbackWorkflowAdapter(primary, fallback)
    return InProcessWorkflowAdapter(engine)

