"""Does the drill actually catch an inline-executing API?

The drill has two independent checks that would fail if the API ran the FSM itself:

1. ``health.dispatch == "queue"`` — caught before any incident is created;
2. ``evidence == 0 and status == QUEUED`` right after ``investigate`` — caught *after*, and
   this is the check that matters, because a deployment could report ``queue`` and still
   execute inline if the engine's dispatch were threaded through incorrectly.

This script disables check 1 and forces thread dispatch, so only check 2 can catch it. If the
drill still fails, both checks work. If it passes, check 2 is decorative.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import experiments.deploy.two_process_drill as drill


def main() -> int:
    original_env = drill.env
    drill.env = lambda **kw: {**original_env(**kw), "SIGNALDESK_DISPATCH": "thread"}

    # Neutralise check 1 by pretending the API reported queue mode.
    original_call = drill._call

    def patched_call(url, *, method="GET", body=None, headers=None):
        status, payload = original_call(url, method=method, body=body, headers=headers)
        if url.endswith("/api/health") and isinstance(payload, dict):
            payload = {**payload, "dispatch": "queue"}
        return status, payload

    drill._call = patched_call
    try:
        result = drill.run()
    except AssertionError as exc:
        print(f"CAUGHT BY CHECK 2: {str(exc)[:200]}")
        return 0
    print(f"NOT CAUGHT: the drill passed with an inline-executing API (status={result.get('run_status_after_api')})")
    return 1


if __name__ == "__main__":
    sys.exit(main())
