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


def test_committed_record_is_partial_coverage_not_full():
    review = load_human(HUMAN)
    result = evaluate(review, _items(), _judge())

    assert result["problems"] == []
    assert result["coverage"]["a_total"] == 20
    assert result["coverage"]["a_reviewed"] == 1
    assert result["complete"] is False
    assert result["coverage"]["a_coverage"] == 0.05


def test_partial_verdict_scores_half_on_the_reviewed_subset():
    review = load_human(HUMAN)
    result = evaluate(review, _items(), _judge())

    assert review.verdicts["k-warehouse-sync"] == "partial"
    assert result["reviewed_mean"] == 0.5


def test_projection_is_labeled_and_never_presented_as_measured():
    review = load_human(HUMAN)
    result = evaluate(review, _items(), _judge())
    report = render(result, _items())

    assert result["projected_mean"] == 0.975
    assert result["projected_from_judge"] == 19
    # The report must carry both numbers and mark the second as a projection.
    assert "已复核子集均分" in report
    assert "投影" in report
    assert "属于投影，不是人工结果" in report
    assert "部分复核，不是全覆盖" in report


def test_report_never_claims_full_review_coverage():
    result = evaluate(load_human(HUMAN), _items(), _judge())
    report = render(result, _items())

    assert "1/20" in report
    assert "已人工抽检 20 条" not in report.replace("不能写成「已人工抽检 20 条」", "")
    assert "G-13 仍然是 blocked" in report


def test_report_states_the_keyword_metric_failure():
    result = evaluate(load_human(HUMAN), _items(), _judge())
    report = render(result, _items())

    assert "关键词指标在这一条上确认失效" in report
    assert "不能声称「记忆让根因命中从 0.55 提升到 1.00」" in report


def test_full_coverage_is_recognised(tmp_path: Path):
    items = _items()
    verdicts = [
        {"case_id": item["case"].case_id, "verdict": "correct"}
        for item in items
        if item["case"].group == "known"
    ]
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
