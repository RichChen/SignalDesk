"""Offline tests for the two-judge comparison (G-24)."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.compare_judges import compare, render
from experiments.memory.export_review_sheet import SHEET_SOURCE, review_items

# Recorded verdicts must keep pointing at the diagnoses they were made against.
RESULTS = SHEET_SOURCE


def _items():
    return review_items(json.loads(RESULTS.read_text(encoding="utf-8")))


def _write(tmp_path: Path, name: str, verdicts, judge="j", family="unknown") -> Path:
    path = tmp_path / name
    path.write_text(
        json.dumps({"judge": judge, "family": family, "verdicts": verdicts}, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def _verdicts(items, a="correct", b="refuse_ok", override=None):
    rows = []
    for item in items:
        case_id = item["case"].case_id
        verdict = a if item["case"].group == "known" else b
        if override and case_id in override:
            verdict = override[case_id]
        rows.append({"case_id": case_id, "verdict": verdict, "note": ""})
    return rows


def test_identical_verdicts_agree_completely(tmp_path: Path):
    items = _items()
    verdicts = _verdicts(items)
    a = _write(tmp_path, "a.json", verdicts, "a", "same-family")
    b = _write(tmp_path, "b.json", verdicts, "b", "cross-family")

    result = compare(items, a, b)

    assert result["cases"] == 31
    assert result["exact_agreement_rate"] == 1.0
    assert result["disagreements"] == []
    assert result["both_failed"] == []


def test_disagreement_is_listed_and_never_averaged(tmp_path: Path):
    items = _items()
    target = next(item for item in items if item["case"].group == "known")["case"].case_id
    a = _write(tmp_path, "a.json", _verdicts(items), "a")
    b = _write(tmp_path, "b.json", _verdicts(items, override={target: "wrong"}), "b")

    result = compare(items, a, b)

    assert len(result["disagreements"]) == 1
    case_id, group, a_verdict, b_verdict = result["disagreements"][0]
    assert case_id == target
    assert group == "known"
    assert {a_verdict, b_verdict} == {"correct", "wrong"}


def test_both_failing_is_the_only_signal_kept(tmp_path: Path):
    items = _items()
    target = next(item for item in items if item["case"].group == "known")["case"].case_id
    a = _write(tmp_path, "a.json", _verdicts(items, override={target: "wrong"}), "a")
    b = _write(tmp_path, "b.json", _verdicts(items, override={target: "wrong"}), "b")

    result = compare(items, a, b)

    assert result["both_failed"] == [target]
    assert result["disagreements"] == []


def test_b_overclaim_and_a_wrong_count_as_the_same_failure(tmp_path: Path):
    items = _items()
    target = next(item for item in items if item["case"].group != "known")["case"].case_id
    a = _write(tmp_path, "a.json", _verdicts(items, override={target: "overclaim"}), "a")
    b = _write(tmp_path, "b.json", _verdicts(items, override={target: "overclaim"}), "b")

    result = compare(items, a, b)

    assert target in result["both_failed"]
    assert result["disagreements"] == []


def test_report_refuses_to_average_and_names_the_judgement_call(tmp_path: Path):
    items = _items()
    target = next(item for item in items if item["case"].group == "known")["case"].case_id
    a = _write(tmp_path, "a.json", _verdicts(items, override={target: "wrong"}), "a", "same-family")
    b = _write(tmp_path, "b.json", _verdicts(items, override={target: "wrong"}), "b", "cross-family")

    report = render(compare(items, a, b), items)

    assert "不要取两个 judge 的平均分" in report
    assert "两者都" not in report  # wording is "两个都判为失手"
    assert "两个都判为失手" in report
    assert target in report


def test_missing_case_in_one_file_is_reported(tmp_path: Path):
    items = _items()
    verdicts = _verdicts(items)
    dropped = verdicts.pop(0)
    a = _write(tmp_path, "a.json", _verdicts(items), "a")
    b = _write(tmp_path, "b.json", verdicts, "b")

    result = compare(items, a, b)

    assert result["cases"] == 30
    assert result["only_in_a"] == [dropped["case_id"]]
