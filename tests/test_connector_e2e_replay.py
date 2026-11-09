import pytest

pytest.importorskip("fastapi")

from experiments.connectors.connector_e2e_replay import run_replay


def test_connector_e2e_replay_is_offline_and_preserves_review_boundary(tmp_path):
    result = run_replay(tmp_path / "connector-replay.db")

    assert result["requests"] == 1
    assert result["request_url"].startswith("http://prometheus.replay/api/v1/query?")
    assert result["evidence_count"] == 3
    assert result["review_evidence_count"] == result["evidence_count"]
    assert result["connector_metadata_ok"] is True
    assert len(result["content_hash"]) == 64
    assert result["chain_valid"] is True
    assert result["review_status"] == "abstain"
    assert result["review_abstain"] is True
    assert result["run_status"] == "AWAITING_APPROVAL"
    assert result["action_status"] == "PENDING"
    assert result["approval_events"] == 1
