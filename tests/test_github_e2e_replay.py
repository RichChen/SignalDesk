import pytest

pytest.importorskip("fastapi")

from experiments.connectors.github_e2e_replay import TOKEN, run_replay


def test_github_e2e_replay_is_offline_and_preserves_review_boundary(tmp_path):
    result = run_replay(tmp_path / "github-replay.db")

    assert result["requests"] == 1
    assert result["request_method"] == "GET"
    assert result["request_url"] == (
        "https://api.github.replay/repos/acme/notification-api/compare/v2026.11.07.2...v2026.11.07.3"
    )
    assert result["authorization_header_present"] is True
    assert result["commits_in_mock"] == 2
    assert result["github_evidence_count"] == 1
    # This incident owns only the GitHub diff, matching runbook, and synthesis.
    assert result["evidence_count"] == 3
    assert result["connector_metadata_ok"] is True
    assert result["review_provenance_complete"] is True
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
    # The synthetic token is only allowed on the request header.
    assert result["token_leaked"] is False
    assert TOKEN.startswith("ghp_")
