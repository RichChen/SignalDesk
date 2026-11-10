"""Tests for the hardened deterministic claim gate.

These tests pin the failure modes documented in
``experiments/rag/CLAIM_ADVERSARIAL_RESULTS.md``: unit conversion, numeric
ranges, scope widening, negation parity, time windows, Chinese/English
normalization and stable reason codes. They also guard the public result shape
so existing callers of ``ground_claims`` keep working untouched.
"""

from app.claim_grounding import (
    GroundingClaim,
    GroundingSource,
    ground_claims,
    ground_claims_hardened,
)


def _citation(claim_text: str, source_text: str, source_id: str = "s1") -> tuple[dict, dict]:
    report = ground_claims_hardened(
        [GroundingClaim("c1", claim_text, (source_id,))],
        [GroundingSource(source_id, source_text, "observation")],
    )
    return report["claims"][0], report["claims"][0]["citations"][0]


def test_unit_conversion_accepts_equivalent_units():
    claim, citation = _citation("latency is 2000 ms", "latency is 2 seconds")
    assert claim["status"] == "supported"
    assert citation["reason"] == "unit_equivalent"

    claim, citation = _citation("memory used is 2 gb", "memory used is 2000 mb")
    assert claim["status"] == "supported"
    assert citation["reason"] == "unit_equivalent"


def test_unit_conflict_is_not_supported():
    for claim_text, source_text in (
        ("latency is 3000 ms", "latency is 2 seconds"),
        ("memory used is 2 gb", "memory used is 512 mb"),
    ):
        claim, citation = _citation(claim_text, source_text)
        assert claim["status"] == "unsupported"
        assert citation["reason"] == "unit_conflict"
        assert citation["support_score"] is not None


def test_incompatible_unit_families_conflict():
    claim, citation = _citation("latency is 2 mb", "latency is 2 seconds")
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "unit_family_conflict"


def test_range_boundary_inside_and_outside():
    claim, citation = _citation("error rate is at most 5 percent", "error rate is 5 percent")
    assert claim["status"] == "supported"
    assert citation["reason"] == "range_satisfied"

    claim, citation = _citation("error rate is above 5 percent", "error rate is 5 percent")
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "numeric_range_conflict"

    claim, citation = _citation("error rate is between 4 and 6 percent", "error rate is 5 percent")
    assert claim["status"] == "supported"
    assert citation["reason"] == "range_satisfied"

    claim, citation = _citation("error rate is between 6 and 9 percent", "error rate is 5 percent")
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "numeric_range_conflict"

    claim, citation = _citation("error rate is >= 5 percent", "error rate is 5 percent")
    assert claim["status"] == "supported"

    claim, citation = _citation("error rate is < 5 percent", "error rate is 5 percent")
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "numeric_range_conflict"


def test_scope_widening_is_rejected():
    claim, citation = _citation("all requests are affected", "only checkout requests are affected")
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "scope_widened"

    # A claim that keeps the source scope must not be rejected.
    claim, _ = _citation("checkout requests are affected", "only checkout requests are affected")
    assert claim["status"] == "supported"


def test_named_scope_mismatch_is_rejected():
    claim, citation = _citation("service-01 latency is 2 seconds", "service-02 latency is 2 seconds")
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "scope_conflict"


def test_single_negation_and_double_negation():
    claim, _ = _citation("rollback did not fail", "rollback did not fail")
    assert claim["status"] == "supported"

    claim, citation = _citation("rollback did not fail", "rollback did fail")
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "polarity_conflict"

    claim, citation = _citation("rollback did not not fail", "rollback did not fail")
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "double_negation_conflict"


def test_time_window_outside_is_rejected():
    claim, citation = _citation(
        "latency was 2 seconds during 10:05-10:08",
        "latency is 2 seconds between 10:00 and 10:10",
    )
    assert claim["status"] == "supported"
    assert citation["reason"] == "time_window_satisfied"

    claim, citation = _citation(
        "latency was 2 seconds during 11:00-11:10",
        "latency is 2 seconds between 10:00 and 10:10",
    )
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "outside_time_window"


def test_time_window_without_evidence_is_not_supported():
    claim, citation = _citation(
        "latency was 2 seconds during 10:05-10:08",
        "latency is 2 seconds",
    )
    assert claim["status"] == "unsupported"
    assert citation["reason"] == "time_window_unverifiable"


def test_source_validity_window_from_metadata():
    sources = [{
        "id": "rb",
        "body": "redis timeout rollback procedure",
        "valid_from": "2026-01-01",
        "valid_to": "2026-03-01",
    }]
    inside = ground_claims_hardened(
        [GroundingClaim("c1", "redis timeout rollback 2026-02-01", ("rb",))],
        sources,
    )["claims"][0]
    assert inside["status"] == "supported"
    assert "time_window_satisfied" in inside["reasons"]

    outside = ground_claims_hardened(
        [GroundingClaim("c2", "redis timeout rollback 2026-05-01", ("rb",))],
        sources,
    )["claims"][0]
    assert outside["status"] == "unsupported"
    assert outside["reason"] == "outside_time_window"


def test_mixed_chinese_english_and_chinese_units():
    claim, citation = _citation(
        "cache hit ratio dropped for checkout",
        "缓存命中率下降，checkout requests show cache misses",
    )
    assert claim["status"] == "supported"
    assert citation["reason"] == "bilingual_normalized_match"

    claim, citation = _citation("延迟是 2000 毫秒", "latency is 2 seconds")
    assert claim["status"] == "supported"
    assert citation["reason"] == "unit_equivalent"


def test_reason_codes_are_stable_across_calls():
    claims = [
        GroundingClaim("c1", "latency is 3000 ms", ("s1",)),
        GroundingClaim("c2", "all requests are affected", ("s2",)),
        GroundingClaim("c3", "latency is 2000 ms", ("s1",)),
    ]
    sources = [
        GroundingSource("s1", "latency is 2 seconds between 10:00 and 10:10", "observation"),
        GroundingSource("s2", "only checkout requests are affected", "observation"),
    ]
    first = ground_claims_hardened(claims, sources)
    second = ground_claims_hardened(claims, sources)
    assert first == second
    assert [item["reason"] for item in first["claims"]] == [
        "unit_conflict", "scope_widened", "unit_equivalent",
    ]


def test_existing_public_result_shape_is_preserved():
    claims = [GroundingClaim("c1", "redis timeout caused rollout errors", ("s1",))]
    sources = [GroundingSource("s1", "redis timeout caused rollout errors", "observation")]
    baseline = ground_claims(claims, sources)
    hardened = ground_claims_hardened(claims, sources)

    assert set(hardened) == set(baseline)
    for key in ("claims", "accepted_citations", "review_citations", "rejected_citations"):
        assert key in hardened
    for key in ("supported_claims", "partial_claims", "unsupported_claims"):
        assert isinstance(hardened[key], int)

    baseline_claim = baseline["claims"][0]
    hardened_claim = hardened["claims"][0]
    assert set(baseline_claim) <= set(hardened_claim)
    for key in ("source_id", "source_type", "version", "status", "support_score",
                "matched_terms", "spans"):
        assert key in hardened_claim["citations"][0]
    assert hardened["claims"][0]["status"] == "supported"
    assert hardened["accepted_citations"] == ["s1"]

    # The frozen lexical baseline never converts units, so it cannot accept the
    # same claim the hardened gate supports.
    lexical = ground_claims(
        [GroundingClaim("c2", "latency is 2000 ms", ("s1",))],
        [GroundingSource("s1", "latency is 2 seconds", "observation")],
    )
    assert lexical["claims"][0]["status"] != "supported"


def test_rejected_and_unknown_sources_keep_stable_reason_codes():
    report = ground_claims_hardened(
        [GroundingClaim("c1", "redis timeout", ("stale", "missing"))],
        [GroundingSource("stale", "redis timeout", status="superseded")],
    )
    reasons = {item["reason"] for item in report["rejected_citations"]}
    assert reasons == {"status_superseded", "unknown_source"}
    citations = report["claims"][0]["citations"]
    assert all(item["status"] == "rejected" for item in citations)


def test_cross_source_composition_needs_each_source_to_contribute():
    claims = [GroundingClaim("c1", "checkout timeout happened after release r42", ("logs", "deploy"))]
    sources = [
        GroundingSource("logs", "Redis timeout retries increased on checkout requests", "observation"),
        GroundingSource("deploy", "release r42 deployed at 09:53 before the alert", "observation"),
    ]
    report = ground_claims_hardened(claims, sources)
    assert report["claims"][0]["status"] == "supported"
    assert report["claims"][0]["reason"] == "cross_source_composition"
    assert set(report["accepted_citations"]) == {"logs", "deploy"}

    # One source that contributes nothing must not be enough to compose support.
    report = ground_claims_hardened(
        [GroundingClaim("c2", "checkout timeout happened after release r42", ("logs", "noise"))],
        [
            GroundingSource("logs", "Redis timeout retries increased on checkout requests", "observation"),
            GroundingSource("noise", "unrelated cache dashboard note", "observation"),
        ],
    )
    assert report["claims"][0]["status"] != "supported"
