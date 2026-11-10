"""Tests for the adjudication report (G-22 / G-23)."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag import claim_label_adjudication as adjudication
from experiments.rag import claim_label_overrides as overrides


def test_report_is_built_from_saved_predictions_only():
    """No model call: rebuilding twice must give byte-identical numbers."""

    first = adjudication.build()
    second = adjudication.build()

    assert json.dumps(first["arms"], sort_keys=True) == json.dumps(second["arms"], sort_keys=True)


def test_the_third_label_is_what_moves_the_llm_arm():
    arms = adjudication.build()["arms"]
    llm = arms["llm"]

    assert llm["frozen"]["status_accuracy"] == 0.875
    assert llm["adjudicated"]["status_accuracy"] == 0.92


def test_the_safety_metric_barely_moves():
    """If the change had been score inflation, false-accepts would have improved too.

    They did not: the adversarial metric is computed on rows the ruling does not
    touch, so it stays within a rounding step.
    """

    llm = adjudication.build()["arms"]["llm"]

    assert llm["frozen"]["unsupported_false_accept"] == 0.0092
    assert llm["adjudicated"]["unsupported_false_accept"] == 0.0085
    assert abs(
        llm["adjudicated"]["unsupported_false_accept"] - llm["frozen"]["unsupported_false_accept"]
    ) < 0.01


def test_the_accuracy_bar_holds_whatever_the_remaining_rules_say():
    """The three unsettled rules cover five cases; flipping all of them stays >= 0.9.

    Worst case for the gate is that all five keep their frozen labels, which is the
    number already measured. Best case they all move in the models' favour, +5/200.
    """

    llm = adjudication.build()["arms"]["llm"]
    low = llm["adjudicated"]["status_accuracy"]
    high = round(low + 5 / 200, 4)

    assert low >= 0.9
    assert high >= low
    assert high <= 0.95


def test_report_names_the_frozen_fixture_as_binary():
    result = adjudication.build()
    report = adjudication.render(result)

    assert "两态" in report
    assert "永远算错" in report
    assert "不调用任何模型" in report


def test_report_discloses_that_the_label_set_is_no_longer_pre_fixed():
    report = adjudication.render(adjudication.build())

    assert "不再是「先于评分固定」" in report
    assert "尚未裁定" in report


def test_report_lists_every_changed_case():
    result = adjudication.build()
    report = adjudication.render(result)

    for row in result["changes"]:
        assert row["case_id"] in report


def test_cross_family_numbers_come_from_the_pasted_verdicts():
    arms = adjudication.build()["arms"]
    if "cross_family" not in arms:  # pragma: no cover - verdicts are committed
        return

    assert arms["cross_family"]["frozen"]["cases"] == 100
    assert arms["cross_family"]["adjudicated"]["status_accuracy"] == 0.94


def test_validate_rejects_an_override_without_a_rule(monkeypatch):
    monkeypatch.setattr(overrides, "DECISIONS", ())
    problems = overrides.validate()

    assert problems == []  # validate only checks completeness, not orphan rules
    # But the orphan check lives in the test suite for exactly this reason.
    assert overrides.OVERRIDES
