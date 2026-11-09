from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / "experiments" / "memory"))
from safety_replay import run


def test_safety_replay_is_deterministic_and_blocks_conflicts():
    result = run()
    assert result["cases"] == 100
    assert result["decision_accuracy"] == 1.0
    assert result["baseline_ambiguous_conflict_selections"] == 25
    assert result["safety_gate_stale_or_deleted_use"] == 0
