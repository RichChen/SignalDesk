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
    llm = adjudication.build()["arms"]["llm"]

    assert llm["frozen"]["status_accuracy"] == 0.875
    assert llm["adjudicated"]["status_accuracy"] == 0.96


def test_the_unexamined_half_is_reported_separately():
    """The headline number is partly mechanical, so the clean half must be visible."""

    selection = adjudication.build()["selection"]

    assert selection["examined"] == 100
    assert selection["unexamined"] == 100
    # No selection effect on the half nobody looked at: this is the usable number.
    assert selection["frozen_unexamined"]["status_accuracy"] == 0.88
    assert selection["frozen_unexamined"]["status_accuracy"] < 0.9
    # The rules do generalise to cases they were not derived from.
    assert selection["adjudicated_unexamined"]["status_accuracy"] == 0.96


def test_every_adjudication_moved_toward_a_rater():
    """Disclosed in the report: no ruling went against both raters.

    If a future ruling does go against both raters, this test failing is the signal
    to update the disclosure rather than to keep the old sentence.
    """

    result = adjudication.build()
    changed = len(result["changes"])
    toward = result["selection"]["changed_toward_raters"]

    assert changed == 19
    assert toward == changed


def test_deterministic_arm_gets_worse_not_better():
    """A change that only inflated one number would improve the deterministic arm too."""

    arms = adjudication.build()["arms"]
    hardened = arms["hardened"]

    assert hardened["adjudicated"]["status_accuracy"] < hardened["frozen"]["status_accuracy"]


def test_report_names_the_frozen_fixture_as_binary():
    report = adjudication.render(adjudication.build())

    assert "两态" in report
    assert "永远算错" in report
    assert "不调用任何模型" in report


def test_report_discloses_the_circularity_and_the_reclassified_trap():
    report = adjudication.render(adjudication.build())

    assert "循环性检查" in report
    assert "把答案改成了和考生一致" in report
    assert "唯一的一次误接收被重定义了" in report
    assert "不再是对抗样本" in report


def test_report_keeps_the_disclosure_that_labels_are_no_longer_pre_fixed():
    report = adjudication.render(adjudication.build())

    assert "不再是「先于评分固定」" in report


def test_report_lists_every_changed_case_and_its_rule():
    result = adjudication.build()
    report = adjudication.render(result)

    for row in result["changes"]:
        assert row["case_id"] in report
        assert row["rule"] in report


def test_cross_family_numbers_come_from_the_pasted_verdicts():
    arms = adjudication.build()["arms"]
    if "cross_family" not in arms:  # pragma: no cover - verdicts are committed
        return

    assert arms["cross_family"]["frozen"]["cases"] == 100
    assert arms["cross_family"]["frozen"]["status_accuracy"] == 0.91


def test_validate_rejects_an_orphan_rule(monkeypatch):
    orphan = dict(overrides.DECISIONS[0], key="a_rule_with_no_cases")
    monkeypatch.setattr(overrides, "DECISIONS", overrides.DECISIONS + (orphan,))

    problems = overrides.validate()

    assert any("没有任何案例" in problem for problem in problems)
