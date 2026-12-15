"""Regression tests for the offline simulation scenario pack."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.simulation_scenarios import run


@pytest.mark.parametrize("mode", ["simulate", "sandbox", "canary"])
def test_all_simulation_modes_cover_the_safety_contract(tmp_path: Path, mode: str):
    summary = run(mode, tmp_path / f"{mode}.db")

    assert summary["passed"] is True
    assert summary["contract"]["external_network_requests"] == 0
    assert summary["contract"]["production_side_effects"] == 0
    assert all(item["passed"] for item in summary["scenarios"].values())
    assert len(summary["artifact_hash"]) == 64


def test_simulation_summary_hash_is_stable(tmp_path: Path):
    first = run("simulate", tmp_path / "first.db")
    second = run("simulate", tmp_path / "second.db")

    assert first["artifact_hash"] == second["artifact_hash"]
