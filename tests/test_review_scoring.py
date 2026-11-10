"""Offline tests for the sheet scorer and the sheet-to-record importer.

Two failure modes are pinned here, both of which already happened once:

* the scorer only accepted the ASCII letter ``x``, so a sheet filled with ``×``
  was reported as "nothing ticked" — the reviewer was told they had done nothing;
* the importer must never let a new sheet silently overwrite a recorded verdict.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.export_review_sheet import SHEET_SOURCE, review_items
from experiments.memory.import_human_review import merge, read_sheet
from experiments.memory.score_review_sheet import (
    TICK_MARKS,
    normalise_ticks,
    parse,
)


def _items():
    return review_items(json.loads(SHEET_SOURCE.read_text(encoding="utf-8")))


def _sheet(a_mark: str = "×", b_mark: str = "×") -> str:
    lines = []
    for index in range(1, 21):
        lines += [f"### A{index:02d} · `case-{index}` · svc", f"评分：  [{a_mark}] 正确    [ ] 部分    [ ] 错误", ""]
    for index in range(1, 12):
        lines += [f"### B{index:02d} · `bcase-{index}` · svc", f"评分：  [ ] 应当拒答    [{b_mark}] 拒答恰当", ""]
    return "\n".join(lines)


@pytest.mark.parametrize("mark", ["x", "X", "×", "✓", "✔", "√", "✕"])
def test_every_common_tick_mark_is_recognised(mark: str):
    report = parse(_sheet(a_mark=mark, b_mark=mark))

    assert report.problems == []
    assert len(report.a_items()) == 20
    assert report.unresolved() == []
    assert report.ticks(report.a_items()[0]) == ["正确"]
    assert report.ticks(report.b_items()[0]) == ["拒答恰当"]


def test_a_blank_bracket_is_still_unfinished():
    report = parse(_sheet(a_mark=" ", b_mark=" "))

    assert len(report.unresolved()) == 31


def test_an_unreadable_mark_is_reported_not_guessed():
    report = parse(_sheet(a_mark="?"))

    assert any("无法识别的标记" in problem for problem in report.problems)
    assert len(report.unresolved()) == 20


def test_two_marks_on_one_item_are_reported():
    line = "评分：  [×] 正确    [✓] 部分    [ ] 错误"
    report = parse(f"### A01 · `k-audit-log` · svc\n{line}\n")

    assert len(report.unresolved()) == 1
    assert "勾了多个" in report.unresolved()[0]


def test_normalise_ticks_clears_marks_but_keeps_the_content():
    text = "评分：  [×] 正确    [ ] 部分    [ ] 错误"

    assert normalise_ticks(text) == "评分：  [ ] 正确    [ ] 部分    [ ] 错误"
    # An unticked line must survive untouched.
    assert normalise_ticks("评分：  [ ] 正确") == "评分：  [ ] 正确"


def test_tick_mark_set_is_documented_and_small():
    # A giant set would accept almost any character, including a typo.
    assert "x" in TICK_MARKS and "×" in TICK_MARKS
    assert "?" not in TICK_MARKS
    assert "o" not in TICK_MARKS
    assert len(TICK_MARKS) <= 12


def test_read_sheet_rejects_an_unfinished_sheet(tmp_path: Path):
    items = _items()
    path = tmp_path / "sheet.md"
    path.write_text(_sheet(a_mark=" "), encoding="utf-8")

    with pytest.raises(SystemExit) as excinfo:
        read_sheet(path, items)
    assert "未填完" in str(excinfo.value)


def test_read_sheet_rejects_a_sheet_with_a_different_case_set(tmp_path: Path):
    items = _items()
    path = tmp_path / "sheet.md"
    path.write_text(_sheet().replace("`case-1`", "`k-audit-log`"), encoding="utf-8")

    with pytest.raises(SystemExit) as excinfo:
        read_sheet(path, items)
    assert "不一致" in str(excinfo.value)


def test_read_sheet_maps_labels_to_verdicts(tmp_path: Path):
    items = _items()
    path = tmp_path / "sheet.md"
    lines = []
    for item in items:
        case_id = item["case"].case_id
        if item["case"].group == "known":
            lines += [f"### A01 · `{case_id}` · svc", "评分：  [×] 正确    [ ] 部分    [ ] 错误", ""]
        else:
            lines += [f"### B01 · `{case_id}` · svc", "评分：  [ ] 应当拒答    [×] 拒答恰当", ""]
    path.write_text("\n".join(lines), encoding="utf-8")

    verdicts = read_sheet(path, items)

    assert set(verdicts) == {item["case"].case_id for item in items}
    assert verdicts["k-audit-log"] == "correct"
    assert verdicts["u-7"] == "refuse_ok"


def _existing(verdicts: dict, disputes=None) -> dict:
    payload = {
        "reviewer": "tester",
        "recorded_at": "2026-11-10",
        "scope": {},
        "verdicts": [{"case_id": k, "verdict": v, "note": "old note"} for k, v in verdicts.items()],
    }
    if disputes:
        payload["disputes"] = disputes
    return payload


def test_merge_keeps_the_earlier_verdict_and_records_the_conflict():
    existing = _existing({"k-warehouse-sync": "partial"})

    merged, conflicts = merge(
        existing,
        {"k-warehouse-sync": "correct"},
        reviewer="tester",
        source="sheet",
        today="2026-11-11",
    )

    assert conflicts and "k-warehouse-sync" in conflicts[0]
    # The earlier verdict stands: a newer sheet does not silently win.
    standing = next(entry for entry in merged["verdicts"] if entry["case_id"] == "k-warehouse-sync")
    assert standing["verdict"] == "partial"
    assert merged["disputes"][0]["case_id"] == "k-warehouse-sync"
    assert merged["disputes"][0]["resolved"] is False
    kinds = {entry["verdict"] for entry in merged["disputes"][0]["verdicts"]}
    assert kinds == {"partial", "correct"}


def test_merge_does_not_invent_a_conflict_when_the_verdicts_agree():
    existing = _existing({"k-audit-log": "correct"})

    merged, conflicts = merge(
        existing, {"k-audit-log": "correct"}, reviewer="tester", source="sheet", today="2026-11-11"
    )

    assert conflicts == []
    assert "disputes" not in merged


def test_merge_records_coverage_from_the_case_set_not_from_the_sheet():
    existing = _existing({"k-warehouse-sync": "partial"})

    merged, _ = merge(
        existing,
        {"k-warehouse-sync": "partial"},
        reviewer="tester",
        source="sheet",
        today="2026-11-11",
    )

    assert merged["scope"]["a_total"] == 20
    assert merged["scope"]["b_total"] == 11
    assert merged["scope"]["a_reviewed"] == 1
    assert merged["scope"]["basis"] == "sheet"


def test_merge_preserves_old_notes():
    existing = _existing({"k-warehouse-sync": "partial"})

    merged, _ = merge(
        existing,
        {"k-warehouse-sync": "partial"},
        reviewer="tester",
        source="sheet",
        today="2026-11-11",
    )

    assert merged["verdicts"][0]["note"] == "old note"
