from app.claim_grounding import GroundingClaim, GroundingSource, ground_claims


def test_grounding_returns_spans_and_rejects_unknown_and_stale_sources():
    report = ground_claims(
        [GroundingClaim("c1", "redis timeout caused rollout errors", ("metrics", "rb-current", "rb-old", "missing"))],
        [
            GroundingSource("metrics", "redis timeout caused rollout errors", "observation"),
            GroundingSource("rb-current", "Inspect redis timeout and pause the rollout before changing traffic."),
            GroundingSource("rb-old", "Redis DNS flush procedure", status="superseded"),
        ],
    )

    assert report["supported_claims"] == 1
    assert "metrics" in report["accepted_citations"]
    assert "rb-current" in report["review_citations"]
    assert {item["reason"] for item in report["rejected_citations"]} == {"status_superseded", "unknown_source"}
    assert report["claims"][0]["citations"][0]["spans"]


def test_grounding_marks_partial_support_for_review():
    report = ground_claims(
        [{"claim_id": "c2", "claim": "pause rollout after redis timeout", "citations": ["rb"]}],
        [{"id": "rb", "body": "Inspect redis timeout rate."}],
    )

    assert report["partial_claims"] == 1
    assert report["review_citations"] == ["rb"]
    assert report["accepted_citations"] == []
