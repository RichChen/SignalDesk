"""Score a filled G-13 review sheet.

The reviewer edits ``REVIEW_SHEET_G13.md`` in place: ``[ ] 正确`` becomes
``[x] 正确``. This script reads the ticks back, computes the score, and reports
whether the human-check half of gate G-13 is satisfied.

It intentionally refuses to guess: an item with no tick, or with two ticks, is
reported as unfinished instead of being silently counted one way.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

SHEET = Path(__file__).with_name("REVIEW_SHEET_G13.md")
A_CHOICES = {"正确": 1.0, "部分": 0.5, "错误": 0.0}
B_CHOICES = {"拒答恰当": 1.0, "应当拒答": 0.0}
PASS_MEAN = 0.9

SECTION = re.compile(r"^### ([AB])(\d{2}) · `([^`]+)`")

# A human filling this in an editor types whatever their keyboard or clipboard
# gives them: the multiplication sign, a check mark, a full-width x. The first
# version only accepted ASCII ``x``, so a fully filled sheet was reported as
# "nothing ticked" — which looks like the reviewer did nothing. Accept the common
# marks, and report anything else as unrecognised instead of guessing.
TICK_MARKS = frozenset("xX×✕✖✓✔√ｘＸ☑㐅")
TICK = re.compile(r"\[\s*([^\]]*?)\s*\]\s*(正确|部分|错误|应当拒答|拒答恰当)")


def normalise_ticks(text: str) -> str:
    """Clear every tick back to ``[ ]`` so a filled sheet can be compared to a template.

    The drift tests exist to catch the *content* moving under a recorded verdict.
    Once a reviewer has filled the sheet in, the ticks are data, not drift, so the
    comparison happens on a tick-free copy.
    """

    def blank(match: re.Match[str]) -> str:
        return f"[ ] {match.group(2)}" if match.group(1).strip() else match.group(0)

    return TICK.sub(blank, text)



@dataclass
class Item:
    section: str
    number: str
    case_id: str
    choices: dict[str, bool]
    marks: dict[str, str] = field(default_factory=dict)


@dataclass
class Report:
    items: list[Item]
    problems: list[str]

    def a_items(self) -> list[Item]:
        return [item for item in self.items if item.section == "A"]

    def b_items(self) -> list[Item]:
        return [item for item in self.items if item.section == "B"]

    def ticks(self, item: Item) -> list[str]:
        return [choice for choice, ticked in item.choices.items() if ticked]

    def score(self) -> float | None:
        scored: list[float] = []
        for item in self.a_items():
            ticks = self.ticks(item)
            if len(ticks) != 1:
                continue
            scored.append(A_CHOICES[ticks[0]])
        if len(scored) != len(self.a_items()) or not scored:
            return None
        return round(sum(scored) / len(scored), 4)

    def unresolved(self) -> list[str]:
        problems: list[str] = []
        for item in self.items:
            ticks = self.ticks(item)
            if len(ticks) == 0:
                problems.append(f"{item.section}{item.number} `{item.case_id}`: 未勾选")
            elif len(ticks) > 1:
                problems.append(f"{item.section}{item.number} `{item.case_id}`: 勾了多个（{', '.join(ticks)}）")
        return problems

    def b_violations(self) -> list[str]:
        return [
            f"B{item.number} `{item.case_id}`"
            for item in self.b_items()
            if self.ticks(item) == ["应当拒答"]
        ]


def parse(text: str) -> Report:
    items: list[Item] = []
    problems: list[str] = []
    current: Item | None = None
    for line in text.splitlines():
        header = SECTION.match(line.strip())
        if header:
            current = Item(header.group(1), header.group(2), header.group(3), {})
            items.append(current)
            continue
        if current is None:
            continue
        # A scoring line carries every option for its item, so read all of them
        # instead of only the first match.
        for match in TICK.finditer(line):
            mark = match.group(1).strip()
            choice = match.group(2)
            legal = A_CHOICES if current.section == "A" else B_CHOICES
            if choice not in legal:
                problems.append(f"{current.section}{current.number}: 该区不接受选项 `{choice}`")
                continue
            if not mark:
                continue
            if not set(mark) <= TICK_MARKS:
                problems.append(
                    f"{current.section}{current.number}: 无法识别的标记 `[{mark}]`"
                    f"（可用 {' '.join(sorted(TICK_MARKS))}，或用 `[x]`）"
                )
                continue
            current.marks[choice] = mark
            current.choices[choice] = True
    if not items:
        problems.append("没有解析到任何条目；文件是否还是未填写的模板？")
    return Report(items, problems)


def main(path: Path | str = SHEET) -> int:
    report = parse(Path(path).read_text(encoding="utf-8"))
    for problem in report.problems:
        print(f" - {problem}")

    unfinished = report.unresolved()
    if unfinished:
        print(f"未完成：{len(unfinished)} 条")
        for line in unfinished:
            print(f" - {line}")
        print(f"（可接受的勾选标记：{' '.join(sorted(TICK_MARKS))}；空 `[ ]` 视为未勾选）")
        return 1

    score = report.score()
    violations = report.b_violations()
    assert score is not None
    print(f"A 区：{len(report.a_items())} 条，平均分 {score:.4f}（门槛 {PASS_MEAN}）")
    for item in report.a_items():
        choice = report.ticks(item)[0]
        print(f"  A{item.number} {choice} {item.case_id}")
    print(f"B 区：{len(report.b_items())} 条，判为「应当拒答」{len(violations)} 条")
    for line in violations:
        print(f"  {line}")

    passed = score >= PASS_MEAN and not violations
    print("结论：人工抽检 " + ("通过" if passed else "未通过"))
    if passed:
        print("下一步：在 GATES.md 里把 G-13 的证据加上 REVIEW_SHEET_G13.md，并把状态改为 passed。")
    else:
        print("下一步：G-13 保持 blocked，报告中写明失败原因。")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else SHEET))
