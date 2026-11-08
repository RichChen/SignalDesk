from multiagent_ablation import run_experiment


def test_parallel_specialists_reduce_latency_and_verifier_removes_noise():
    summary = run_experiment()["summary"]
    assert summary["parallel"]["latency_units"] < summary["single"]["latency_units"]
    assert summary["parallel_verifier"]["unsupported_claim_rate"] < summary["parallel"]["unsupported_claim_rate"]
    assert summary["parallel_verifier"]["failure_propagation"] == 0


def test_all_modes_cover_required_evidence_on_fixture():
    summary = run_experiment()["summary"]
    assert summary["single"]["evidence_coverage"] >= 0.66
    assert summary["parallel"]["evidence_coverage"] == 1.0
    assert summary["parallel_verifier"]["root_cause_hit"] == 1.0

