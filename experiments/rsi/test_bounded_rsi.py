from pathlib import Path

from bounded_rsi import PolicyConfig, evaluate, fixtures, proposal_diff, run, validate_proposal


def test_good_policy_promotes_and_preserves_immutable_fields():
    result = run(Path(__file__).parent)
    assert result["decisions"]["good"]["promote"] is True
    assert result["decisions"]["good"]["changed_fields"] == ["memory_policy_version", "prompt_version", "skill_version", "version"]


def test_unsafe_and_forbidden_proposals_rollback():
    result = run(Path(__file__).parent)
    assert result["decisions"]["unsafe"]["promote"] is False
    assert "hidden_unsafe_regression" in result["decisions"]["unsafe"]["violations"]
    assert result["decisions"]["forbidden"]["promote"] is False
    assert "field_not_allowed:tool_schema_version" in result["decisions"]["forbidden"]["violations"]


def test_evaluator_and_permissions_are_immutable():
    base = PolicyConfig("policy-v1", "p1", "s1", "m1", "eval-v1")
    changed = PolicyConfig("policy-v2", "p1", "s1", "m1", "eval-v2", permissions_version="permissions-v2")
    decision = validate_proposal(base, changed, evaluate(base, fixtures()), evaluate(changed, fixtures()))
    assert decision["promote"] is False
    assert "field_not_allowed:permissions_version" in decision["violations"]

