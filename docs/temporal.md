# Optional Temporal workflow backend

SignalDesk keeps the in-process worker as the default so the offline demo and tests need no Temporal server. Set `SIGNALDESK_WORKFLOW_BACKEND=temporal` only when a Temporal server is available.

Install the optional client:

```powershell
pip install -e ".[temporal]"
```

Configure the target if it is not local:

```powershell
$env:SIGNALDESK_WORKFLOW_BACKEND="temporal"
$env:SIGNALDESK_TEMPORAL_TARGET="127.0.0.1:7233"
$env:SIGNALDESK_TEMPORAL_NAMESPACE="default"
$env:SIGNALDESK_TEMPORAL_TASK_QUEUE="signaldsk"
```

The adapter exposes start, pause, resume, and approval signals. It does not connect during module import; a caller must explicitly connect the adapter before starting a workflow. If `temporalio` is not installed or the server is unavailable, the application should report that backend as unavailable and fall back to the in-process adapter at the deployment boundary.

The current workflow is a control-plane seam. Production integration still needs a worker process, Activity implementations for telemetry and evidence persistence, idempotency keys, and a versioned migration plan before the Temporal backend becomes the default.

