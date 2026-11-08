from experiments.model_ablation.run_experiment import build_cases, run


def test_case_fixture_is_stable():
    cases = build_cases()
    assert len(cases) == 12
    assert cases[0].required_citations == ("rb-001",)


def test_offline_ablation_is_reproducible():
    result = run(limit=2)
    assert result["remote_configured"] is False
    assert set(result["summary"]) == {"single", "parallel", "parallel_verifier"}
    assert result["cases"] == 2

