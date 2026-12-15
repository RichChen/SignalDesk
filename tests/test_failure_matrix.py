from __future__ import annotations

from experiments.replay.failure_matrix import FAILURE_POINTS, manifest_hash, run_matrix


def test_fixed_failure_matrix_recovers_every_checkpoint():
    result = run_matrix()

    assert result["suite"] == "recovery-matrix.v1"
    assert result["manifest_hash"] == manifest_hash()
    assert tuple(result["failure_points"]) == FAILURE_POINTS
    assert result["passed"] is True
    assert result["failures"] == []
    assert len(result["rows"]) == len(FAILURE_POINTS)
    assert {row["fail_at"] for row in result["rows"]} == set(FAILURE_POINTS)
    assert all(row["status"] == "COMPLETED" for row in result["rows"])
    assert all(row["side_effect_count"] == 1 for row in result["rows"])
    assert all(row["trace_complete"] for row in result["rows"])
