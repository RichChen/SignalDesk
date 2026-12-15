from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError, WorkflowAlreadyStartedError
from temporalio.worker import Worker


TASK_QUEUE = "signaldsk-temporal-spike"
attempts: dict[str, int] = {}


@activity.defn
async def evidence_activity(incident_id: str) -> list[str]:
    attempts[incident_id] = attempts.get(incident_id, 0) + 1
    if attempts[incident_id] == 1:
        raise ApplicationError("simulated transient evidence failure", type="TransientEvidence", non_retryable=False)
    return ["metrics", "logs", "deploy"]


@workflow.defn
class IncidentWorkflow:
    def __init__(self) -> None:
        self.approved = False
        self.approval_transitions = 0

    @workflow.run
    async def run(self, incident_id: str) -> dict[str, Any]:
        evidence = await workflow.execute_activity(
            evidence_activity,
            incident_id,
            start_to_close_timeout=timedelta(seconds=10),
            retry_policy=RetryPolicy(maximum_attempts=3),
        )
        await workflow.wait_condition(lambda: self.approved)
        return {
            "incident_id": incident_id,
            "evidence": evidence,
            "status": "COMPLETED",
            "approval_transitions": self.approval_transitions,
        }

    @workflow.signal
    async def approve(self) -> None:
        if not self.approved:
            self.approved = True
            self.approval_transitions += 1


async def run() -> dict[str, object]:
    # Keep repeated in-process runs independent; otherwise the module-level activity
    # counter makes the second run skip the simulated transient failure.
    attempts.clear()
    client = await Client.connect("127.0.0.1:7233")
    worker = Worker(client, task_queue=TASK_QUEUE, workflows=[IncidentWorkflow], activities=[evidence_activity])
    worker_task = asyncio.create_task(worker.run())
    await asyncio.sleep(1)
    workflow_id = f"signaldsk-temporal-{int(time.time())}"
    handle = await client.start_workflow(IncidentWorkflow.run, "inc-temporal-1", id=workflow_id, task_queue=TASK_QUEUE)
    duplicate_start = False
    try:
        await client.start_workflow(IncidentWorkflow.run, "inc-temporal-1", id=workflow_id, task_queue=TASK_QUEUE)
    except WorkflowAlreadyStartedError:
        duplicate_start = True
    await asyncio.sleep(1)
    await handle.signal(IncidentWorkflow.approve)
    await handle.signal(IncidentWorkflow.approve)
    result = await handle.result()
    attempts_seen = attempts.get("inc-temporal-1", 0)
    worker_task.cancel()
    try:
        await worker_task
    except asyncio.CancelledError:
        pass
    duplicate_signal_safe = result.get("approval_transitions") == 1
    return {"workflow_id": workflow_id, "result": result, "activity_attempts": attempts_seen, "duplicate_start_rejected": duplicate_start, "duplicate_signal_safe": duplicate_signal_safe}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), indent=2))

