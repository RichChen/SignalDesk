"""Tests for the adjudicated label overlay (G-22 / G-23).

The overlay exists so that a corrected label never destroys the frozen record. These
tests pin the properties that make the correction auditable: the frozen fixture is
untouched, every override cites a settled rule, and the two boundaries that keep the
relabeling from swallowing the adversarial set.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag import claim_label_overrides as overrides
from experiments.rag.claim_holdout_eval import build_fixture


def test_overlay_is_structurally_valid():
    assert overrides.validate() == []


def test_the_frozen_fixture_keeps_its_original_labels():
    """Correcting a label must not rewrite history."""

    _, cases = build_fixture()
    frozen = {case.case_id: case.expected for case in cases}

    assert frozen["tw-01"] == "supported"
    assert frozen["tw-19"] == "supported"
    assert frozen["lt-19"] == "unsupported"
    _, adjudicated = overrides.adjudicated_fixture()
    after = {case.case_id: case.expected for case in adjudicated}
    assert after["tw-01"] == "partial"
    assert after["tw-19"] == "partial"
    assert after["lt-19"] == "supported"


def test_the_narrowed_quantity_cases_change_and_the_interval_cases_do_not():
    """A validity interval really does apply pointwise, so its cases must not move."""

    changed = {row["case_id"] for row in overrides.diff()}
    narrowed = {row["case_id"] for row in overrides.diff() if row["rule"] == "time_window_quantity_subset"}

    assert "tw-15" not in changed  # a date inside a validity interval
    assert "tw-16" not in changed  # a date outside it
    assert narrowed == {
        "tw-01", "tw-03", "tw-05", "tw-07", "tw-09",
        "tw-11", "tw-13", "tw-17", "tw-19",
    }


def test_contradictions_stay_unsupported():
    """Only an *ungrounded* clause softens to partial; a contradicted one does not.

    Without this boundary, every wrong number in the fixture would turn into a hedge
    and the negative class would lose its teeth.
    """

    changed = {row["case_id"] for row in overrides.diff()}

    for case_id in ("xs-08", "xs-10", "xs-12", "xs-16", "xs-18", "xs-20"):
        assert case_id not in changed, case_id


def test_every_override_cites_a_settled_rule_with_a_matching_verdict():
    rules = {decision["key"]: decision for decision in overrides.DECISIONS}

    assert rules
    for case_id, (expected, rationale, rule_key) in overrides.OVERRIDES.items():
        assert rule_key in rules, case_id
        assert expected == rules[rule_key]["decision"], case_id
        assert rationale.strip(), case_id


def test_every_decision_is_named_dated_and_is_not_empty():
    for decision in overrides.DECISIONS:
        assert decision["decided_by"].strip()
        assert decision["decided_at"].strip()
        assert decision["rule"].strip()
        assert decision["why"].strip()
        # A ruling without a stated cost is a ruling that hides its trade-off.
        assert decision["cost"].strip()
        assert overrides.by_rule()[decision["key"]], decision["key"]


def test_the_overlay_introduces_the_third_label():
    _, frozen = build_fixture()
    _, adjudicated = overrides.adjudicated_fixture()

    assert {case.expected for case in frozen} == {"supported", "unsupported"}
    assert {case.expected for case in adjudicated} == {"supported", "partial", "unsupported"}


def test_apply_overrides_does_not_mutate_input():
    _, cases = build_fixture()
    before = [case.expected for case in cases]

    overrides.apply_overrides(cases)

    assert [case.expected for case in cases] == before


def test_rationale_is_rewritten_not_copied():
    """The old rationale states the retired rule, so it must not survive."""

    _, adjudicated = overrides.adjudicated_fixture()
    by_id = {case.case_id: case for case in adjudicated}

    assert "lies inside the cited" not in by_id["tw-03"].rationale
    assert "only certified over" in by_id["tw-03"].rationale


def test_the_single_documented_false_accept_is_the_one_rule_a_relabels():
    """Rule A turns the only false-accept into a true positive, by definition.

    This is a side effect, not a fix, and the report says so. Pinning it here means a
    future change cannot quietly claim the false-accept rate improved without saying
    which adversarial case was reclassified.
    """

    from experiments.rag.claim_label_adjudication import rules_of_the_only_false_accept

    accepts = rules_of_the_only_false_accept()

    assert [row["case_id"] for row in accepts] == ["lt-19"]
    assert accepts[0]["now"] == "supported"
    assert accepts[0]["rule"] == "semantic_equivalence"
