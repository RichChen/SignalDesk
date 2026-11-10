"""Tests for the adjudicated label overlay (G-22 / G-23).

The overlay exists so that a corrected label never destroys the frozen record. These
tests pin the properties that make the correction auditable: the frozen fixture is
untouched, every override cites a settled rule, and no override targets a case the
rule was never about.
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
    assert frozen["tw-05"] == "supported"
    assert frozen["tw-19"] == "supported"
    # And the adjudicated copy is what changed.
    _, adjudicated = overrides.adjudicated_fixture()
    after = {case.case_id: case.expected for case in adjudicated}
    assert after["tw-01"] == "partial"
    assert after["tw-05"] == "partial"
    assert after["tw-19"] == "partial"


def test_only_the_narrowed_quantity_cases_change():
    """A validity interval really does apply pointwise, so its cases must not move."""

    changed = {row["case_id"] for row in overrides.diff()}

    assert "tw-15" not in changed  # a date inside a validity interval
    assert "tw-16" not in changed  # a date outside it
    assert changed == {
        "tw-01", "tw-03", "tw-05", "tw-07", "tw-09",
        "tw-11", "tw-13", "tw-17", "tw-19",
    }


def test_every_override_belongs_to_a_settled_rule():
    assert overrides.DECISIONS, "未裁定的规则不应产生覆盖"
    for case_id, (expected, rationale) in overrides.OVERRIDES.items():
        assert expected == overrides.DECISIONS[0]["decision"], case_id
        assert rationale.strip(), case_id


def test_every_decision_is_named_and_dated():
    for decision in overrides.DECISIONS:
        assert decision["decided_by"].strip()
        assert decision["decided_at"].strip()
        assert decision["rule"].strip()
        assert decision["why"].strip()
        # A ruling without a stated cost is a ruling that hides its trade-off.
        assert decision["cost"].strip()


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
    """The old rationale says "inside the window", which is the rule being retired."""

    _, adjudicated = overrides.adjudicated_fixture()
    by_id = {case.case_id: case for case in adjudicated}

    assert "lies inside the cited" not in by_id["tw-03"].rationale
    assert "only certified over" in by_id["tw-03"].rationale
