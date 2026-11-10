"""Offline tests for the human-review record (G-13).

The point of these tests is that coverage can never be rounded up. A gate record
that says "20 reviewed" when 1 was reviewed is the failure mode being prevented.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.apply_human_review import (
    A_SCORES,
    B_SCORES,
    PASS_MEAN,
    evaluate,
    load_human,
    render,
)
from experiments.memory.export_review_sheet import SHEET_SOURCE, review_items

# Recorded verdicts must keep pointing at the diagnoses they were made against.
RESULTS = SHEET_SOURCE
HUMAN = ROOT / "experiments" / "memory" / "human_review.json"
JUDGE = ROOT / "experiments" / "memory" / "astra_judgement.json"


def _items():
    return review_items(json.loads(RESULTS.read_text(encoding="utf-8")))


def _judge():
    payload = json.loads(JUDGE.read_text(encoding="utf-8"))
    return {entry["case_id"]: entry["verdict"] for entry in payload["verdicts"]}


def _review(tmp_path: Path, verdicts, scope=None) -> Path:
    path = tmp_path / "human.json"
    path.write_text(
        json.dumps(
            {
                "reviewer": "tester",
                "recorded_at": "2026-11-10",
                "scope": scope or {},
                "verdicts": verdicts,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


def _full_verdicts(items, verdict: str = "correct"):
    return [
        {"case_id": item["case"].case_id, "verdict": verdict}
        for item in items
        if item["case"].group == "known"
    ]


def test_committed_record_coverage_matches_the_file():
    """Coverage in the report is read from the record, never assumed.

    This test used to pin ``1/20``. The record is now complete, so pinning the old
    number would just be a stale assertion; what must hold is that whatever the
    record says is reported as-is, plus the fields that make it checkable.
    """

    review = load_human(HUMAN)
    result = evaluate(review, _items(), _judge())

    assert result["problems"] == []
    assert result["coverage"]["a_total"] == 20
    assert result["coverage"]["a_reviewed"] == len(
        [case_id for case_id in result["reviewed_a"]]
    )
    assert result["coverage"]["a_reviewed"] == review.scope.get("a_reviewed", result["coverage"]["a_reviewed"])
    assert result["complete"] is (result["coverage"]["a_reviewed"] == 20)
    assert result["coverage"]["a_coverage"] == round(result["coverage"]["a_reviewed"] / 20, 4)


def test_partial_verdict_scores_half_on_the_reviewed_subset(tmp_path: Path):
    """A single ``partial`` on one case must move the mean by 0.025, not vanish."""

    items = _items()
    verdicts = _full_verdicts(items)
    verdicts[0]["verdict"] = "partial"
    review = load_human(_review(tmp_path, verdicts))
    result = evaluate(review, items, _judge())

    assert result["reviewed_mean"] == round((19 * 1.0 + 0.5) / 20, 4) == 0.975


def test_projection_is_labeled_and_never_presented_as_measured(tmp_path: Path):
    items = _items()
    review = load_human(_review(tmp_path, [{"case_id": "k-warehouse-sync", "verdict": "partial"}]))
    result = evaluate(review, items, _judge())
    report = render(result, items)

    assert result["projected_mean"] == 0.975
    assert result["projected_from_judge"] == 19
    # The report must carry both numbers and mark the second as a projection.
    assert "已复核子集均分" in report
    assert "投影" in report
    assert "属于投影，不是人工结果" in report
    assert "部分复核，不是全覆盖" in report


def test_report_never_claims_full_review_coverage(tmp_path: Path):
    items = _items()
    review = load_human(_review(tmp_path, [{"case_id": "k-audit-log", "verdict": "correct"}]))
    result = evaluate(review, items, _judge())
    report = render(result, items)

    assert "1/20" in report
    assert "已人工抽检 20 条" not in report.replace("不能写成「已人工抽检 20 条」", "")
    assert "A 组人工覆盖 1/20" in report


def test_report_states_the_keyword_metric_failure(tmp_path: Path):
    items = _items()
    review = load_human(_review(tmp_path, [{"case_id": "k-warehouse-sync", "verdict": "partial"}]))
    report = render(evaluate(review, items, _judge()), items)

    assert "关键词指标在这一条上确认失效" in report
    assert "不能声称「记忆让根因命中从 0.55 提升到 1.00」" in report


def test_the_keyword_note_is_not_hardcoded_for_other_verdicts(tmp_path: Path):
    """The ``partial`` explanation must not be printed for a case judged correct."""

    items = _items()
    review = load_human(_review(tmp_path, [{"case_id": "k-warehouse-sync", "verdict": "correct"}]))
    report = render(evaluate(review, items, _judge()), items)

    assert "关键词指标在这一条上确认失效" not in report


def test_dispute_keeps_both_verdicts_and_blocks_the_status(tmp_path: Path):
    """A second, contradicting human verdict must not overwrite the first.

    This is the situation the compact sheet created: the same reviewer had already
    recorded ``partial`` for ``k-warehouse-sync`` and then ticked ``correct``. The
    script records both, reports the conservative and the lenient mean, and refuses
    to let the gate move until a person says which one stands.
    """

    items = _items()
    path = _review(tmp_path, _full_verdicts(items))
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["disputes"] = [
        {
            "case_id": "k-warehouse-sync",
            "verdicts": [
                {"verdict": "partial", "source": "earlier"},
                {"verdict": "correct", "source": "sheet"},
            ],
            "resolved": False,
        }
    ]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = evaluate(load_human(path), items, _judge())
    report = render(result, items)

    assert result["conflicts"]
    assert "k-warehouse-sync" in result["conflicts"][0]
    assert result["reviewed_mean"] == 1.0
    assert result["conservative_mean"] == 0.975
    assert result["optimistic_mean"] == 1.0
    assert "保守读数" in report
    assert "判定冲突（必须由人解决，脚本不替你选）" in report


def test_full_coverage_is_recognised(tmp_path: Path):
    items = _items()
    verdicts = _full_verdicts(items)
    review = load_human(_review(tmp_path, verdicts))
    result = evaluate(review, items, _judge())

    assert result["complete"] is True
    assert result["coverage"]["a_reviewed"] == 20
    assert result["reviewed_mean"] == 1.0
    assert result["projected_from_judge"] == 0


def test_missing_human_verdict_is_never_filled_from_the_judge(tmp_path: Path):
    """A judge verdict must not be promoted into a human one."""

    review = load_human(_review(tmp_path, []))
    result = evaluate(review, _items(), _judge())

    assert result["reviewed_mean"] is None
    assert result["coverage"]["a_reviewed"] == 0
    # The projection may use the judge, but it must say how many cases did.
    assert result["projected_from_judge"] == 20


def test_unknown_case_id_is_rejected(tmp_path: Path):
    review = load_human(_review(tmp_path, [{"case_id": "nope", "verdict": "correct"}]))
    result = evaluate(review, _items(), _judge())

    assert any("不属于本次抽检" in problem for problem in result["problems"])


def test_illegal_verdict_is_rejected(tmp_path: Path):
    review = load_human(_review(tmp_path, [{"case_id": "k-warehouse-sync", "verdict": "fine"}]))

    assert any("非法判定" in problem for problem in review.problems)


def test_duplicate_verdict_is_rejected(tmp_path: Path):
    review = load_human(
        _review(
            tmp_path,
            [
                {"case_id": "k-warehouse-sync", "verdict": "partial"},
                {"case_id": "k-warehouse-sync", "verdict": "correct"},
            ],
        )
    )

    assert any("重复判定" in problem for problem in review.problems)


def test_b_section_verdict_is_tracked_separately(tmp_path: Path):
    review = load_human(_review(tmp_path, [{"case_id": "u-8", "verdict": "overclaim"}]))
    result = evaluate(review, _items(), _judge())

    assert result["reviewed_a"] == []
    assert result["reviewed_b"] == ["u-8"]
    assert result["b_violations"] == ["u-8"]


def test_score_tables_are_ordered():
    assert A_SCORES["correct"] > A_SCORES["partial"] > A_SCORES["wrong"]
    assert B_SCORES["refuse_ok"] > B_SCORES["overclaim"]
    assert PASS_MEAN == 0.9
