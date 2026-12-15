"""Run the fixed pre-RL recovery matrix against the durable FSM contract.

Each case injects one crash after a named checkpoint, reloads the persisted state, and
finishes the run. The matrix is deliberately deterministic and dependency-free. It verifies
that recovery reaches the same terminal state, keeps one side effect, and preserves a complete
trace at every failure point.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.orchestration.durable_compare import STEPS, run_adapter

SUITE_VERSION = "recovery-matrix.v1"
FAILURE_POINTS: tuple[str | None, ...] = (None, *STEPS)
SUITE_MANIFEST = {
    "suite": SUITE_VERSION,
    "adapter": "fsm",
    "failure_points": list(FAILURE_POINTS),
    "contract": {
        "terminal_status": "COMPLETED",
        "side_effect_count": 1,
        "trace_complete": True,
    },
}


def manifest_hash() -> str:
    payload = json.dumps(SUITE_MANIFEST, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def run_matrix() -> dict[str, Any]:
    rows = [
        run_adapter("fsm", failure_point, duplicate_approval=failure_point is None)
        for failure_point in FAILURE_POINTS
    ]
    failures = []
    for row in rows:
        if row["status"] != "COMPLETED":
            failures.append(f"{row['fail_at']}: terminal status {row['status']}")
        if row["side_effect_count"] != 1:
            failures.append(f"{row['fail_at']}: side_effect_count={row['side_effect_count']}")
        if not row["trace_complete"]:
            failures.append(f"{row['fail_at']}: trace incomplete")
    return {
        "suite": SUITE_VERSION,
        "adapter": "fsm",
        "manifest_hash": manifest_hash(),
        "failure_points": list(FAILURE_POINTS),
        "rows": rows,
        "passed": not failures,
        "failures": failures,
        "contract": dict(SUITE_MANIFEST["contract"]),
    }


if __name__ == "__main__":
    result = run_matrix()
    output = Path(__file__).with_name("FAILURE_MATRIX_RESULTS.json")
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "rows"}, ensure_ascii=False, indent=2))
