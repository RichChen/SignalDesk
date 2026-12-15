import pytest

pytest.importorskip("fastapi")

from experiments.connectors.loki_staging_replay import run_replay


def test_loki_staging_http_replay_closes_the_evidence_loop(tmp_path):
    result = run_replay(tmp_path / "staging.db")
    assert result["requests"] == 1
    assert result["evidence_count"] >= 1
    assert result["staging_evidence_count"] == 1
    assert result["connector_metadata_ok"] is True
    assert result["chain_valid"] is True
    assert result["chain_checked"] == result["evidence_count"]
    assert result["review_evidence_count"] == result["evidence_count"]
    assert result["review_provenance_complete"] is True
    assert result["run_status"] == "AWAITING_APPROVAL"
    assert result["token_leaked"] is False
    assert result["external_network_requests"] == 0
