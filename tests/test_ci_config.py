"""Structural checks for the CI wiring.

These tests deliberately avoid a YAML parser: the repository does not depend on
one, and the properties that matter here are textual (which command appears,
in what order, and which references are forbidden).  A real remote run is the
only way to validate the workflow end to end.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
CI_LOCAL = ROOT / "scripts" / "ci_local.py"


def _workflow_text() -> str:
    assert WORKFLOW.is_file(), f"missing CI workflow: {WORKFLOW}"
    return WORKFLOW.read_text(encoding="utf-8")


def test_workflow_runs_gates_and_tests():
    text = _workflow_text()

    assert "scripts/check_gates.py" in text
    assert "pytest" in text


def test_gate_check_precedes_pytest():
    """The ledger check must stay its own step before pytest.

    Ordering is the whole point: a drift report at the top of the log is
    readable, while the same failure inside test output is easy to miss.
    """

    text = _workflow_text()

    assert text.index("scripts/check_gates.py") < text.index("pytest")


def test_workflow_matrix_covers_supported_python_versions():
    text = _workflow_text()

    assert "3.11" in text
    assert "3.13" in text


def test_workflow_checks_frontend_syntax():
    text = _workflow_text()

    assert "node --check frontend/app.js" in text


def test_workflow_has_no_secret_references():
    """CI needs no credentials; a token reference is a review smell."""

    assert "secrets." not in _workflow_text()


def test_workflow_runs_on_push_and_pull_request():
    text = _workflow_text()

    assert "push:" in text
    assert "pull_request:" in text
    assert "concurrency:" in text


def test_ci_local_supports_skip_node():
    assert CI_LOCAL.is_file(), f"missing local CI runner: {CI_LOCAL}"
    assert "--skip-node" in CI_LOCAL.read_text(encoding="utf-8")


def test_ci_local_compiles():
    completed = subprocess.run(
        [sys.executable, "-m", "py_compile", str(CI_LOCAL)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
