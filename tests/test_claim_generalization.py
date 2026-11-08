from experiments.rag.claim_generalization_eval import build_fixture, evaluate


def test_generalization_fixture_has_expected_categories_and_size():
    sources, cases = build_fixture()
    assert len(sources) == 100
    assert len(cases) == 200
    assert {case.category for case in cases} == {
        "exact", "paraphrase", "negation", "numeric_conflict", "temporal_conflict",
        "cross_source", "partial", "unsupported", "stale", "unknown",
    }


def test_generalization_metrics_expose_lexical_limitations():
    result = evaluate()
    metrics = result["metrics"]
    assert metrics["stale_rejection_rate"] == 1.0
    assert metrics["unknown_rejection_rate"] == 1.0
    assert metrics["cross_source_recall"] == 0.0
    assert metrics["negation_false_accept_rate"] == 1.0
