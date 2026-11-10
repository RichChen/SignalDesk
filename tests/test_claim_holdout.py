"""Tests for the G-22 independent holdout fixture and its evaluator.

The holdout only means something if it stays fixed and if its labels are
contractual rather than derived from the arm under test. These tests pin the
fixture shape, the label contract, determinism, metric ranges and the fact that
the report is actually written.
"""

from __future__ import annotations

import json

from experiments.rag import claim_holdout_eval as holdout


def test_fixture_has_200_claims_and_20_per_category():
    sources, cases = holdout.build_fixture()

    assert len(cases) >= 200
    counts = {category: 0 for category in holdout.CATEGORIES}
    for case in cases:
        counts[case.category] += 1
    assert set(counts) == set(holdout.CATEGORIES)
    assert all(count >= 20 for count in counts.values()), counts
    assert len({case.domain for case in cases}) >= 10
    assert len(sources) >= len(holdout.DOMAINS)


def test_every_case_declares_a_valid_label_and_rationale():
    sources, cases = holdout.build_fixture()
    source_ids = {source.source_id for source in sources}

    for case in cases:
        assert case.expected in holdout.VALID_EXPECTED, case.case_id
        assert case.rationale.strip(), case.case_id
        assert case.claim.text.strip(), case.case_id
        assert case.claim.citations, case.case_id
        for source_id in case.claim.citations:
            assert source_id in source_ids, (case.case_id, source_id)


def test_fixture_does_not_reuse_the_adversarial_service_templates():
    _, cases = holdout.build_fixture()

    assert not any("service-" in case.claim.text.lower() for case in cases)


def test_evaluation_is_deterministic_without_latency():
    first = holdout.evaluate(measure_latency=False)
    second = holdout.evaluate(measure_latency=False)

    assert first["arms"] == second["arms"]
    for arm in first["arms"]:
        assert first["rows"][arm] == second["rows"][arm]
        for row in first["rows"][arm]:
            assert row["latency_ms"] == 0.0


def test_three_arm_metrics_are_probabilities():
    result = holdout.evaluate(measure_latency=False)

    assert set(result["arms"]) == set(holdout.available_arms())
    assert "hardened" in result["arms"]
    assert "lexical" in result["arms"]
    for arm, summary in result["arms"].items():
        metrics = summary["metrics"]
        for key in (
            "status_accuracy",
            "supported_precision",
            "supported_recall",
            "unsupported_false_accept_rate",
            "unsupported_false_reject_rate",
        ):
            assert 0.0 <= metrics[key] <= 1.0, (arm, key, metrics[key])
        assert metrics["cases"] == 200
        assert metrics["p50_latency_ms"] >= 0.0
        assert metrics["p95_latency_ms"] >= metrics["p50_latency_ms"]
        for category, values in summary["by_category"].items():
            assert category in holdout.CATEGORIES
            assert values["cases"] == 20
            assert 0.0 <= values["status_accuracy"] <= 1.0
            assert 0.0 <= values["false_accept_rate"] <= 1.0


def test_report_and_json_are_written(tmp_path):
    result = holdout.evaluate(measure_latency=False)
    markdown_path, json_path = holdout.write_results(tmp_path, result)

    assert markdown_path.exists()
    assert json_path.exists()

    markdown = markdown_path.read_text(encoding="utf-8")
    for heading in (
        "## Three-arm comparison",
        "## Per-category status accuracy",
        "## Honest disclosure about this holdout",
        "## Recommendation for G-22",
    ):
        assert heading in markdown

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["fixture"].endswith("200 claims / 81 sources")
    assert payload["labeling"]
    for arm in holdout.available_arms():
        assert len(payload["rows"][arm]) == 200
        assert payload["arms"][arm]["metrics"]["cases"] == 200
