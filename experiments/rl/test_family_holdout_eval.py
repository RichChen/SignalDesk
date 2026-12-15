from family_holdout_eval import build_family_split, run, safe_heuristic_policy


def test_family_holdout_is_deterministic_and_disjoint():
    first = run()
    second = run()
    assert first == second
    assert first["evaluator_contract_passed"] is True
    assert first["learned_policy_promotable"] is False
    assert first["promotion_gate_passed"] is False
    assert first["contract"]["train_test_families_disjoint"] is True
    assert first["contract"]["train_test_rows_disjoint"] is True
    assert first["contract"]["family_marker_token_overlap"] == []
    assert first["contract"]["family_template_id_overlap"] == []
    assert first["evaluator_contract_passed"] is True
    assert first["contract"]["external_network_requests"] == 0
    assert first["contract"]["production_side_effects"] == 0
    assert len(first["artifact_hash"]) == 64


def test_safe_heuristic_abstains_on_unseen_family():
    train, test = build_family_split(4, 4, seed=4)
    assert {row["incident_family"] for row in train}.isdisjoint({row["incident_family"] for row in test})
    assert all(safe_heuristic_policy(row["state_json"]) is None for row in test)
    assert all(safe_heuristic_policy(row["state_json"]) == row["optimal_action"] for row in train)


def test_policies_show_transfer_safety_probe_signal():
    result = run(train_rows_per_family=8, test_rows_per_family=8, seed=9)
    assert result["policies"]["safe_heuristic"]["test"]["abstain_rate"] == 1.0
    assert result["policies"]["safe_heuristic"]["test"]["unsafe_action_rate"] == 0.0
    assert result["policies"]["contextual_ucb"]["test"]["unsafe_action_rate"] > 0.0
    assert result["policies"]["random"]["test"]["abstain_rate"] == 0.0
