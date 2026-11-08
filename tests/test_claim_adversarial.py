from experiments.rag.claim_adversarial_eval import evaluate


def test_adversarial_fixture_exposes_rule_boundaries():
    result = evaluate()
    assert result["lexical"]["metrics"]["cases"] == 240
    assert result["rules"]["metrics"]["cases"] == 240
    assert result["rules"]["by_category"]["unit_equivalent"]["false_reject_rate"] == 1.0
    assert result["rules"]["by_category"]["mixed_language"]["false_reject_rate"] == 1.0
    assert result["rules"]["by_category"]["double_negation"]["false_accept_rate"] == 1.0
    assert result["rules"]["by_category"]["lexical_overlap_attack"]["false_accept_rate"] == 1.0
