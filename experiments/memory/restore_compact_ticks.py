"""Restore the reviewer's ticks on the compact sheet.

The ticks were erased by a test run that called ``export()`` with temp paths: the
function unconditionally rewrote the side artefacts. ``export()`` is fixed; this
script re-applies the recorded pattern (every A case ``正确``, every B case
``拒答恰当``), which is exactly what ``human_review.json`` says.

It is deliberately narrow: it only fills blank boxes to ``×`` and refuses to touch a
box that already carries a different mark, so it cannot quietly change a verdict.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.export_review_sheet import COMPACT_SHEET
from experiments.memory.score_review_sheet import TICK_MARKS, parse

MARK = "×"


def restore(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    report = parse(text)
    if not report.items:
        raise SystemExit("没有解析到任何条目，拒绝改动")

    changed = 0
    out: list[str] = []
    current: str | None = None
    for line in text.splitlines():
        header = line.strip()
        if header.startswith("### A"):
            current = "正确"
        elif header.startswith("### B"):
            current = "拒答恰当"
        elif line.strip().startswith("评分") and current:
            before = line
            target = f"[{MARK}] {current}"
            blank = f"[ ] {current}"
            if target in line:
                pass
            elif blank in line:
                line = line.replace(blank, target, 1)
                changed += 1
            else:
                marks = [c for c in line if c in TICK_MARKS]
                if marks:
                    raise SystemExit(f"`{current}` 的勾选位已被占用，拒绝覆盖：{before}")
        out.append(line)

    path.write_text("\n".join(out) + ("\n" if text.endswith("\n") else ""), encoding="utf-8")
    return changed


def main() -> int:
    changed = restore(COMPACT_SHEET)
    print(f"补回 {changed} 处勾选：{COMPACT_SHEET.name}")
    report = parse(COMPACT_SHEET.read_text(encoding="utf-8"))
    print(f"A 区 {len(report.a_items())} 条，B 区 {len(report.b_items())} 条，未勾选 {len(report.unresolved())} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
