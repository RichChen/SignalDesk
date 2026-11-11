"""Repository hygiene: state produced by running something must not be committed.

This exists because it already happened. The two-process drill writes a SQLite file and two
logs under ``data/drill/``, and ``.gitignore`` had ``data/*.db``, which does not match files in
subdirectories. A ``git add -A`` therefore committed a 114KB database and two log files — the
kind of noise that is invisible in a diff and grows every run.

The test reads ``.gitignore`` patterns through ``git check-ignore`` rather than re-implementing
glob matching, so it agrees with git by construction.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=60
    )


def _tracked() -> set[str]:
    result = _git("ls-files")
    if result.returncode != 0:  # pragma: no cover - not a git checkout
        pytest.skip("not a git repository")
    return set(result.stdout.split())


def test_no_runtime_state_is_tracked():
    tracked = _tracked()

    offenders = [
        path
        for path in tracked
        if path.startswith("data/")
        and path != "data/.gitkeep"
    ]

    assert offenders == [], f"runtime state is tracked: {offenders}"


@pytest.mark.parametrize(
    "path",
    [
        "data/drill/drill.db",
        "data/drill/api.log",
        "data/drill/worker.log",
        "data/signaldsk.db",
        "data/smoke.db-wal",
        "data/nested/deeper/file.db",
    ],
)
def test_generated_paths_are_ignored(path: str):
    result = _git("check-ignore", "-q", path)

    assert result.returncode == 0, f"{path} would be committed"


def test_the_gitkeep_placeholder_is_still_tracked():
    """The directory must survive a fresh clone, so one file is intentionally kept."""

    assert "data/.gitkeep" in _tracked()
