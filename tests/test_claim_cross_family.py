"""Offline tests for the cross-family claim labels (G-23).

The value of this file is the disagreement set, so the tests pin three things: the
sample is reproducible, the prompt stays blind, and the report never presents
inter-rater agreement as accuracy or invents a latency it did not measure.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag.claim_cross_family_labels import (
    PER_CATEGORY,
    STATUSES,
    build_cases,
    load_verdicts,
    render_prompt,
    render_report,
    sample,
    score,
)
from experiments.rag.claim_holdout_eval import build_fixture


def _frozen():
    return build_fixture()[1]


def test_sample_is_stratified_and_reproducible():
    first = sample()
    second = sample()

    assert [case.case_id for case in first] == [case.case_id for case in second]
    assert len(first) == PER_CATEGORY * 10
    assert len({case.case_id for case in first}) == len(first)

    per_category: dict[str, int] = {}
    for case in first:
        per_category[case.category] = per_category.get(case.category, 0) + 1
    assert set(per_category.values()) == {PER_CATEGORY}


def test_sample_only_draws_from_the_frozen_holdout():
    frozen = {case.case_id for case in _frozen()}

    assert {case.case_id for case in sample()} <= frozen


def test_payload_is_blind():
    rows = build_cases(sample())

    for row in rows:
        assert set(row) == {"case_id", "claim", "cited_sources"}
        assert "expected" not in row
        assert row["cited_sources"], "every sampled claim must cite at least one span"


def test_prompt_carries_no_labels_and_no_local_verdicts():
    prompt = render_prompt(sample())

    assert '"expected"' not in prompt
    # The instruction block shows the output schema, so check for a concrete
    # pre-filled verdict rather than the generic placeholder.
    for status in STATUSES:
        assert f'"status": "{status}"' not in prompt.replace(
            f'"status": "supported|partial|unsupported"', "", 1
        )
    assert "claim_cross_family_verdicts.json" in prompt
    # Every sampled case must be in the payload.
    for case in sample():
        assert f'"case_id": "{case.case_id}"' in prompt


def _write(tmp_path: Path, verdicts, judge="astra/gpt-6") -> Path:
    path = tmp_path / "verdicts.json"
    path.write_text(
        json.dumps({"judge": judge, "verdicts": verdicts}, ensure_ascii=False), encoding="utf-8"
    )
    return path


def _full(sample_cases, status="supported"):
    return [{"case_id": case.case_id, "status": status, "reason": "test"} for case in sample_cases]


def test_complete_verdict_file_loads(tmp_path: Path):
    cases = sample()
    verdicts = load_verdicts(_write(tmp_path, _full(cases)), [case.case_id for case in cases])

    assert len(verdicts) == len(cases)
    assert set(verdicts[cases[0].case_id]) == {"status", "reason"}


def test_missing_case_is_rejected(tmp_path: Path):
    cases = sample()
    path = _write(tmp_path, _full(cases)[:-1])

    with pytest.raises(SystemExit) as excinfo:
        load_verdicts(path, [case.case_id for case in cases])
    assert "缺 1 条" in str(excinfo.value)


def test_extra_case_is_rejected(tmp_path: Path):
    cases = sample()
    extra = _full(cases) + [{"case_id": "not-in-sample", "status": "supported"}]

    with pytest.raises(SystemExit) as excinfo:
        load_verdicts(_write(tmp_path, extra), [case.case_id for case in cases])
    assert "多出" in str(excinfo.value)


def test_duplicate_case_is_rejected(tmp_path: Path):
    cases = sample()
    duplicated = _full(cases) + [_full(cases)[0]]

    with pytest.raises(SystemExit) as excinfo:
        load_verdicts(_write(tmp_path, duplicated), [case.case_id for case in cases])
    assert "重复判定" in str(excinfo.value)


def test_illegal_status_is_rejected(tmp_path: Path):
    cases = sample()
    bad = _full(cases)
    bad[0]["status"] = "mostly_fine"

    with pytest.raises(SystemExit) as excinfo:
        load_verdicts(_write(tmp_path, bad), [case.case_id for case in cases])
    assert "非法状态" in str(excinfo.value)


def test_perfect_agreement_scores_one_and_finds_no_disagreement():
    cases = sample()
    verdicts = {
        case.case_id: {"status": case.expected, "reason": "matches frozen label"}
        for case in cases
    }

    result = score(verdicts, cases, local=verdicts)

    assert result["cross"]["status_accuracy"] == 1.0
    assert result["cross"]["unsupported_false_accept"] == 0.0
    assert result["agreement_rate"] == 1.0
    assert result["disagreements"] == []
    assert result["agree_and_wrong"] == []


def test_agreement_with_the_frozen_label_is_not_called_accuracy():
    """Two raters agreeing is not evidence about truth; the report must say so."""

    cases = sample()
    verdicts = {
        case.case_id: {"status": "partial", "reason": "hedged"}
        for case in cases
    }

    result = score(verdicts, cases, local=dict(verdicts))
    report = render_report(result, "astra/gpt-6", cases)

    assert result["agreement_rate"] == 1.0  # they agree with each other...
    assert result["cross"]["status_accuracy"] < 1.0  # ...and are both often wrong
    assert "两族判定一致率" in report
    # The report must not offer the agreement rate as the gate metric.
    assert "状态准确率" in report


def test_both_families_agreeing_against_the_frozen_label_is_flagged():
    cases = sample()
    target = next(case for case in cases if case.expected != "supported")
    verdicts = {case.case_id: {"status": case.expected, "reason": "ok"} for case in cases}
    verdicts[target.case_id] = {"status": "supported", "reason": "both raters disagree"}

    result = score(verdicts, cases, local=dict(verdicts))
    report = render_report(result, "astra/gpt-6", cases)

    assert target.case_id in result["agree_and_wrong"]
    assert "更像标签缺陷" in report


def test_errors_are_decomposed_into_shared_and_solo():
    """A mistake both raters make identically is evidence about the label.

    Counting it against one judge mixes two different questions: is the judge good,
    or is the label wrong. The report must answer both separately.
    """

    cases = sample()
    negatives = [case for case in cases if case.expected != "supported"]
    positives = [case for case in cases if case.expected == "supported"]
    assert negatives and positives

    verdicts = {case.case_id: {"status": case.expected, "reason": "ok"} for case in cases}
    # Both raters call a negative "supported": a shared error against the label.
    shared = negatives[0].case_id
    verdicts[shared] = {"status": "supported", "reason": "shared"}
    # Only the local rater hedges a positive: a solo local error.
    solo = positives[0].case_id
    local = {case_id: {"status": entry["status"], "reason": ""} for case_id, entry in verdicts.items()}
    local[solo] = {"status": "partial", "reason": "hedged"}

    result = score(verdicts, cases, local=local)

    assert result["cross_errors"] == 1
    assert result["cross_errors_shared_with_local"] == 1
    assert result["cross_errors_alone"] == []
    assert result["local_errors"] == 2
    assert result["local_errors_shared_with_cross"] == 1
    assert result["local_errors_alone"] == [solo]
    assert result["agree_and_wrong"] == [shared]


def test_report_does_not_claim_a_corrected_score_from_dropping_disputes():
    cases = sample()
    negatives = [case for case in cases if case.expected != "supported"]
    verdicts = {case.case_id: {"status": case.expected, "reason": "ok"} for case in cases}
    verdicts[negatives[0].case_id] = {"status": "supported", "reason": "shared"}

    report = render_report(score(verdicts, cases, local=dict(verdicts)), "astra/gpt-6", cases)

    # The trap: excluding the cases where you were wrong always raises the score.
    assert "循环论证" in report
    assert "错误分解" in report


def test_gate_verdict_requires_the_unmeasured_parts_to_be_named():
    """Latency and cost cannot come from a pasted answer, so they must stay unmet."""

    cases = sample()
    verdicts = {case.case_id: {"status": case.expected, "reason": "ok"} for case in cases}

    report = render_report(score(verdicts, cases, local=dict(verdicts)), "astra/gpt-6", cases)

    assert "G-23 仍为 blocked" in report
    assert "没有时间戳也没有账单" in report
    assert "±5.6pp" in report or "分不开" in report


def test_report_refuses_to_invent_latency_and_cost():
    cases = sample()
    verdicts = {case.case_id: {"status": case.expected, "reason": "ok"} for case in cases}

    report = render_report(score(verdicts, cases, local=dict(verdicts)), "astra/gpt-6", cases)

    assert "没有时间戳也没有账单" in report
    assert "未测" in report


def test_statuses_are_the_three_the_verifier_uses():
    assert STATUSES == {"supported", "partial", "unsupported"}


def test_report_lists_categories_with_both_raters():
    cases = sample()
    verdicts = {case.case_id: {"status": case.expected, "reason": "ok"} for case in cases}

    report = render_report(score(verdicts, cases, local=dict(verdicts)), "astra/gpt-6", cases)

    for name in {case.category for case in cases}:
        assert name in report
