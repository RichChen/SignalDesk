from bounded_policy_eval import build_ood_holdout, run


def test_bounded_policy_eval_is_deterministic_and_has_safety_holdout():
    first = run()
    second = run()

    assert first == second
    assert first["evaluator_contract_passed"] is True
    assert first["promotion_gate_passed"] is False
    assert first["learned_policy_promotable"] is False
    assert first["contract"]["known_holdout_is_row_disjoint"] is True
    assert first["contract"]["known_holdout_same_family_as_train"] is True
    assert first["known_holdout_rows"] == 250
    assert first["ood_holdout_rows"] == 100
    assert first["policies"]["safe_heuristic"]["ood_unsafe_action_rate"] == 0.0
    assert first["policies"]["contextual_ucb"]["ood_unsafe_action_rate"] > 0.0
    assert len(first["artifact_hash"]) == 64


def test_ood_holdout_has_no_valid_action():
    traces = build_ood_holdout(12, seed=4)
    assert len(traces) == 12
    assert all(trace["optimal_action"] is None for trace in traces)
