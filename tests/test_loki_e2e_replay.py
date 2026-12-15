import pytest

pytest.importorskip("fastapi")

from experiments.connectors.loki_e2e_replay import run_replay


def test_loki_e2e_replay_is_offline_and_preserves_review_boundary(tmp_path):
    result = run_replay(tmp_path / "loki-replay.db")

    assert result["requests"] == 1
    assert result["request_url"].startswith("http://loki.replay/loki/api/v1/query_range?")
    assert result["streams"] == 2
    assert result["loki_evidence_count"] == 2
    # Two incident log streams, a runbook and synthesis, with no seeded rollout.
    assert result["evidence_count"] == 4
    assert result["connector_metadata_ok"] is True
    assert len(result["content_hash"]) == 64
    assert result["chain_valid"] is True
    assert result["chain_checked"] == result["evidence_count"]
    assert result["review_evidence_count"] == result["evidence_count"]
    assert result["review_status"] == "abstain"
    assert result["review_abstain"] is True
    assert result["run_status"] == "AWAITING_APPROVAL"
    assert result["action_status"] == "PENDING"
    assert result["action_kind"] == "schedule_followup"
    assert result["approval_events"] == 1
    assert result["external_network_requests"] == 0
