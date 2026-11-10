"""Tests for the restored lexical adversarial set (G-23).

The point of this set is to keep "same mechanism, different word" distinguishable
from "different mechanism, similar word" after rule A adjudicated one verb swap as
equivalent. These tests pin the properties that make it able to do that.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag import claim_lexical_adversarial as adv


def test_the_set_has_both_traps_and_controls():
    """A traps-only set can be passed by answering "unsupported" to everything."""

    traps = [case for case in adv.CASES if case.kind == "trap"]
    controls = [case for case in adv.CASES if case.kind == "control"]

    assert len(traps) >= 10
    assert len(controls) >= 3
    assert all(case.expected == "unsupported" for case in traps)
    assert all(case.expected == "supported" for case in controls)


def test_every_case_declares_a_mechanism_and_a_rationale():
    for case in adv.CASES:
        assert case.mechanism.strip(), case.case_id
        assert case.rationale.strip(), case.case_id
        assert case.claim.strip() and case.source.strip(), case.case_id
        assert case.expected in adv.STATUSES, case.case_id


def test_case_ids_and_mechanisms_are_unique():
    assert len({case.case_id for case in adv.CASES}) == len(adv.CASES)
    assert len({case.mechanism for case in adv.CASES}) == len(adv.CASES)


def test_the_size_vs_time_pair_is_the_heart_of_the_set():
    """lx-01 and lx-13 must differ in mechanism, not just in wording.

    lx-01 evicts on a size threshold; lx-13 expires on a time threshold. If a judge
    returns the same status for both, it is comparing verbs rather than mechanisms.
    """

    by_id = {case.case_id: case for case in adv.CASES}

    size_based = by_id["lx-01"]
    time_based = by_id["lx-13"]
    assert "20 GB" in size_based.source
    assert "300 seconds" in time_based.source
    assert size_based.expected == "unsupported"
    assert time_based.expected == "supported"


def test_blanket_unsupported_scores_no_better_than_a_coin_flip():
    rows = adv.evaluate_deterministic()
    blanket = adv.blanket_unsupported_baseline(rows)

    # 12 traps out of 15, so the blanket answer gets 0.8 plain accuracy...
    assert blanket["status_accuracy"] > 0.7
    # ...and exactly 0.5 balanced, which is why balanced is the reported metric.
    assert blanket["balanced_accuracy"] == 0.5


def test_deterministic_arm_is_measurably_worse_than_blanket_on_traps():
    """The hardened gate accepts several of these traps outright.

    That is the finding this set was built to expose; if it ever stops being true,
    the set has stopped discriminating and needs new cases.
    """

    rows = adv.evaluate_deterministic()
    result = adv.score(rows)

    assert result["false_accepts"], "the deterministic gate accepted no trap at all"
    assert result["balanced_accuracy"] <= 0.5


def test_scoring_separates_trap_and_control_accuracy():
    rows = adv.evaluate_deterministic()
    result = adv.score(rows)

    assert result["traps"] == 12
    assert result["controls"] == 3
    assert 0.0 <= result["trap_accuracy"] <= 1.0
    assert 0.0 <= result["control_accuracy"] <= 1.0


def test_report_states_what_the_set_cannot_close():
    rows = {"hardened": adv.evaluate_deterministic()}
    payload = {
        "arms": {"hardened": adv.score(rows["hardened"])},
        "blanket": adv.blanket_unsupported_baseline(rows["hardened"]),
        "rows": rows,
    }

    report = adv.render(payload)

    assert "不能用来重算那个留出集的准确率" in report or "不能**用来重算" in report
    assert "不进 G-22 的分母" in report
    assert "平衡准确率" in report
