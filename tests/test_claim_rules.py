from experiments.rag.claim_rules_eval import evaluate


def test_rules_reduce_known_claim_failure_modes():
    metrics = evaluate()["metrics"]
    assert metrics["negation_false_accept_rate"] == 0.0
    assert metrics["numeric_conflict_false_accept_rate"] == 0.0
    assert metrics["temporal_conflict_false_accept_rate"] == 0.0
    assert metrics["cross_source_recall"] == 1.0
    assert metrics["paraphrase_recall"] == 1.0
