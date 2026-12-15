"""Run the CI checks locally, in the same order as GitHub Actions.

The workflow is the source of truth for remote enforcement, but waiting for a
push to discover a broken ledger wastes a review cycle.  This script runs the
same three checks on any platform:

1. ``scripts/check_gates.py`` (ledger drift)
2. ``pytest -q`` (regressions)
3. ``node --check frontend/app.js`` (frontend syntax, skipped when Node is absent)

Standard library only.  Exit code 0 means every executed check passed; 1 means
at least one check failed.  A skipped Node check is not a failure.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PASSED = "passed"
FAILED = "failed"
SKIPPED = "skipped"


def _run(label: str, command: list[str], *, env: dict[str, str] | None = None) -> str:
    """Run one check from the repository root and print a clear verdict."""

    print(f"==> {label}", flush=True)
    print(f"    $ {' '.join(command)}", flush=True)
    completed = subprocess.run(command, cwd=ROOT, env=env)
    if completed.returncode == 0:
        print(f"PASS: {label}", flush=True)
        return PASSED
    print(f"FAIL: {label} (exit code {completed.returncode})", flush=True)
    return FAILED


def _node_check(skip_node: bool) -> tuple[str, str]:
    """Return the Node check verdict and the reason for it."""

    if skip_node:
        return SKIPPED, "requested with --skip-node"

    node = shutil.which("node")
    if node is None:
        return SKIPPED, "node not found on PATH"

    verdict = _run("frontend syntax", [node, "--check", "frontend/app.js"])
    return verdict, "" if verdict == PASSED else "node --check failed"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the same gate, test, and frontend checks as CI."
    )
    parser.add_argument(
        "--skip-node",
        action="store_true",
        help="skip the frontend syntax check even when Node is installed",
    )
    parser.add_argument(
        "--db",
        help="database path or Postgres DSN for pytest; defaults to a temporary SQLite file",
    )
    args = parser.parse_args(argv)

    results: list[tuple[str, str, str]] = []

    verdict = _run(
        "gate ledger",
        [sys.executable, str(ROOT / "scripts" / "check_gates.py")],
    )
    results.append(("gate ledger", verdict, "" if verdict == PASSED else "ledger drift"))

    temporary_dir: tempfile.TemporaryDirectory[str] | None = None
    if args.db:
        pytest_db = args.db
    else:
        temporary_dir = tempfile.TemporaryDirectory(prefix="signaldsk-ci-")
        pytest_db = str(Path(temporary_dir.name) / "ci.db")
    pytest_env = os.environ.copy()
    pytest_env["SIGNALDESK_DB_PATH"] = pytest_db
    try:
        verdict = _run(
            "pytest",
            [sys.executable, "-m", "pytest", "-q"],
            env=pytest_env,
        )
    finally:
        if temporary_dir is not None:
            temporary_dir.cleanup()
    results.append(("pytest", verdict, "" if verdict == PASSED else "test failure"))

    node_verdict, node_reason = _node_check(args.skip_node)
    results.append(("frontend syntax", node_verdict, node_reason))

    print("", flush=True)
    print("CI summary", flush=True)
    for label, verdict, reason in results:
        suffix = f" ({reason})" if reason else ""
        print(f"  {verdict.upper():<7} {label}{suffix}", flush=True)

    failures = [label for label, verdict, _ in results if verdict == FAILED]
    if failures:
        print(f"CI FAILED: {', '.join(failures)}", flush=True)
        return 1
    print("CI passed", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
