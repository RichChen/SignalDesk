from semantic_ood import build_memory, conflict_cases, deletion_cases, exact_cases, ood_cases, paraphrase_cases, run


def test_semantic_gate_exposes_paraphrase_and_ood_tradeoff():
    result = run()
    assert result["categories"]["paraphrase"]["b0"]["hit_rate"] == 0.0
    assert result["categories"]["paraphrase"]["char_tfidf"]["hit_rate"] == 1.0
    assert result["categories"]["ood"]["b0"]["false_positive_rate"] == 0.0
    assert result["categories"]["ood"]["char_tfidf"]["false_positive_rate"] == 1.0
    assert result["deletion_residual"] == 0
