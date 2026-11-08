from app.citation_gate import CitationSource, sources_from_evidence, validate_citations


def test_gate_keeps_observations_and_current_runbook_but_rejects_stale_and_unknown():
    sources = sources_from_evidence(
        [{"source": "metrics"}, {"source": "logs"}],
        [
            {"id": "rb-current", "version": "v4", "status": "active"},
            {"id": "rb-old", "version": "v2", "status": "superseded"},
        ],
    )

    report = validate_citations(["metrics", "rb-current", "rb-old", "made-up"], sources)

    assert report["accepted"] == ["metrics", "rb-current"]
    assert report["accepted_by_type"] == {"observation": ["metrics"], "runbook": ["rb-current"]}
    assert {item["reason"] for item in report["rejected"]} == {"status_superseded", "unknown_source"}


def test_gate_deduplicates_and_preserves_policy_source_type():
    report = validate_citations(
        ["policy-v7", "policy-v7"],
        [CitationSource("policy-v7", "policy", version="v7", status="approved")],
    )

    assert report["accepted"] == ["policy-v7"]
    assert report["accepted_by_type"] == {"policy": ["policy-v7"]}
