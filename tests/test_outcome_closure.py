from experiments.rl.outcome_closure import run


def test_outcome_closure_replay_is_terminal_and_duplicate_safe():
    result = run(20)
    assert result["trajectories"] == 20
    assert result["terminal_rate"] == 1.0
    assert result["terminal_outcome_rate"] == 1.0
    assert result["duplicate_safe"] is True
