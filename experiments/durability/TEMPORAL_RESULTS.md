# Temporal spike

The first recorded output predates two reproducibility fixes: the activity attempt counter
was reset between runs, and duplicate approval signals are now idempotent state transitions
whose safety is asserted from the returned transition count. Regenerate this report before
using the JSON values as current evidence.

This experiment uses the pinned `temporalio==1.35.0` SDK with `temporalio/temporal:1.4.1` and a local dev server on `127.0.0.1:7233`.

Run:

```powershell
experiments\durability\.venv-temporal\Scripts\python.exe experiments\durability\temporal_spike.py
```

The workflow has one retryable activity failure, waits for an approval signal, rejects a duplicate workflow start, and receives the approval signal twice. The result records activity attempts and duplicate-start behavior. This is a focused SDK/server smoke test, not a production load benchmark.

Observed on 2026-11-08:

```json
{
  "status": "COMPLETED",
  "activity_attempts": 2,
  "duplicate_start_rejected": true,
  "duplicate_signal_safe": true,
  "evidence": ["metrics", "logs", "deploy"]
}
```

The first activity attempt failed with a retryable `TransientEvidence` error and Temporal retried it successfully. The pinned server was `temporalio/temporal:1.4.1` (digest `sha256:9844298258519ebece82b3253f1ee1fc4eb8d87b7abcc264cfb676be342c74a5`) and the Python SDK was `temporalio==1.35.0`.

