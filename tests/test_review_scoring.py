"""Offline tests for the G-13 review-sheet scorer."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.export_review_sheet import render_sheet, review_items
from experiments.memory.score_review_sheet import PASS_MEAN, parse

RESULTS = ROOT / "experiments" / "memory" / "calibrated_memory_results.json"


def _template() -> str:
    payload = json.loads(RESULTS.read_text(encoding="utf-8"))
    return render_sheet(review_items(payload))


def _score_lines(lines: list[str]) -> list[int]:
    return [index for index, line in enumerate(lines) if line.startswith("评分：")]


def _tick(lines: list[str], position: int, choice: str) -> None:
    """Tick one option on the ``position``-th scoring line (0-based)."""

    index = _score_lines(lines)[position]
    lines[index] = lines[index].replace(f"[ ] {choice}", f"[x] {choice}")


def _a_count(lines: list[str]) -> int:
    return len([line for line in lines if line.startswith("### A")])


def _fill_all(a_choice: str = "正确", b_choice: str = "拒答恰当") -> list[str]:
    lines = _template().splitlines()
    for position in range(_a_count(lines)):
        _tick(lines, position, a_choice)
    for position in range(_a_count(lines), len(_score_lines(lines))):
        _tick(lines, position, b_choice)
    return lines


def test_unfilled_template_reports_every_item_as_unfinished():
    report = parse(_template())

    assert len(report.items) == 31
    assert len(report.unresolved()) == 31
    assert report.score() is None


def test_perfect_review_passes_the_bar():
    report = parse("\n".join(_fill_all()))

    assert report.unresolved() == []
    assert report.score() == 1.0
    assert report.score() >= PASS_MEAN
    assert report.b_violations() == []


def test_partial_marks_halve_the_score():
    report = parse("\n".join(_fill_all(a_choice="部分")))

    assert report.score() == 0.5
    assert report.score() < PASS_MEAN


def test_one_wrong_diagnosis_still_clears_the_bar():
    lines = _fill_all()
    index = _score_lines(lines)[0]
    lines[index] = lines[index].replace("[x] 正确", "[x] 错误")

    report = parse("\n".join(lines))

    assert report.score() == 0.95
    assert report.score() >= PASS_MEAN


def test_two_wrong_diagnoses_sit_exactly_on_the_boundary():
    lines = _fill_all()
    for position in (0, 1):
        index = _score_lines(lines)[position]
        lines[index] = lines[index].replace("[x] 正确", "[x] 错误")

    report = parse("\n".join(lines))

    assert report.score() == 0.9
    assert report.score() >= PASS_MEAN


def test_three_wrong_diagnoses_fail_the_bar():
    lines = _fill_all()
    for position in (0, 1, 2):
        index = _score_lines(lines)[position]
        lines[index] = lines[index].replace("[x] 正确", "[x] 错误")

    report = parse("\n".join(lines))

    assert report.score() == 0.85
    assert report.score() < PASS_MEAN


def test_an_abstention_violation_blocks_the_gate():
    lines = _fill_all()
    index = _score_lines(lines)[_a_count(lines)]
    # Swap the tick: a reviewer who changes their mind should not leave two ticks.
    lines[index] = lines[index].replace("[x] 拒答恰当", "[ ] 拒答恰当")
    lines[index] = lines[index].replace("[ ] 应当拒答", "[x] 应当拒答")

    report = parse("\n".join(lines))

    assert report.score() == 1.0
    assert len(report.b_violations()) == 1


def test_double_tick_is_reported_not_guessed():
    lines = _fill_all()
    index = _score_lines(lines)[0]
    lines[index] = lines[index].replace("[ ] 部分", "[x] 部分")

    report = parse("\n".join(lines))

    assert any("勾了多个" in problem for problem in report.unresolved())


def test_cross_section_choice_is_rejected():
    lines = _fill_all()
    index = _score_lines(lines)[_a_count(lines)]
    # A "正确" tick on a B scoring line is not a legal B answer.
    lines[index] = lines[index] + "    [x] 正确"

    report = parse("\n".join(lines))

    assert any("该区不接受选项" in problem for problem in report.problems)


def test_legend_lines_are_ignored():
    """The instructions contain ``[x] 正确`` examples and must not be scored."""

    report = parse(_template())

    assert report.items
    assert all(not any(item.choices.values()) for item in report.items)
