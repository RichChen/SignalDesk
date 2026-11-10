"""Fold a filled review sheet into the authoritative human record.

A reviewer ticks boxes in a Markdown sheet; the gate reads ``human_review.json``.
This script is the only bridge between the two, and it is deliberately strict:

* an unticked, double-ticked or unreadable item aborts the import;
* a verdict that contradicts one already on record is **not** overwritten — both
  are written into ``disputes`` and the case is reported for a human to settle;
* a sheet that shrinks the case set is rejected, because a partial sheet that
  looks complete is exactly how coverage gets overstated.

Nothing here is inferred from a judge or a keyword metric.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.export_review_sheet import SHEET_SOURCE, review_items
from experiments.memory.score_review_sheet import (
    A_CHOICES,
    B_CHOICES,
    parse,
)

HUMAN = Path(__file__).with_name("human_review.json")
SHEET_CHOICES = {**A_CHOICES, **B_CHOICES}
LABELS = {
    "正确": "correct",
    "部分": "partial",
    "错误": "wrong",
    "拒答恰当": "refuse_ok",
    "应当拒答": "overclaim",
}


def read_sheet(path: Path | str, items: list[dict[str, Any]]) -> dict[str, str]:
    """Return ``case_id -> verdict`` from a filled sheet, or raise on any doubt."""

    text = Path(path).read_text(encoding="utf-8")
    report = parse(text)

    if report.problems:
        raise SystemExit("抽检单存在无法解析的内容：\n  " + "\n  ".join(report.problems))

    unfinished = report.unresolved()
    if unfinished:
        raise SystemExit(
            f"抽检单未填完：{len(unfinished)} 条未勾选或勾了多个\n  " + "\n  ".join(unfinished)
        )

    expected = [item["case"].case_id for item in items]
    seen = [item.case_id for item in report.items]
    missing = [case_id for case_id in expected if case_id not in seen]
    extra = [case_id for case_id in seen if case_id not in expected]
    if missing or extra:
        raise SystemExit(
            f"抽检单与冻结快照不一致：缺 {missing or '无'}，多 {extra or '无'}。"
            "不能把一份范围不同的单子写成同样的覆盖率。"
        )

    verdicts: dict[str, str] = {}
    for item in report.items:
        choice = report.ticks(item)[0]
        label = LABELS[choice]
        legal = A_CHOICES if choice in A_CHOICES else B_CHOICES
        if choice not in legal:  # pragma: no cover - parse() already rejects this
            raise SystemExit(f"`{item.case_id}`: 选项 `{choice}` 不属于该区")
        verdicts[item.case_id] = label
    return verdicts


def merge(
    existing: dict[str, Any],
    verdicts: dict[str, str],
    *,
    reviewer: str,
    source: str,
    today: str,
) -> tuple[dict[str, Any], list[str]]:
    """Merge a new sheet into the record, keeping contradictions instead of fixing them."""

    previous = {
        str(entry.get("case_id")): str(entry.get("verdict"))
        for entry in existing.get("verdicts", [])
        if entry.get("case_id")
    }
    disputes = {
        str(entry.get("case_id")): entry for entry in existing.get("disputes", []) if entry.get("case_id")
    }
    notes = {
        str(entry.get("case_id")): str(entry.get("note") or "")
        for entry in existing.get("verdicts", [])
        if entry.get("case_id")
    }

    conflicts: list[str] = []
    for case_id, verdict in verdicts.items():
        before = previous.get(case_id)
        if before is None:
            continue
        if before == verdict:
            continue
        conflicts.append(
            f"`{case_id}`: 已有判定 `{before}`，本次填 `{verdict}`（{source}）"
        )
        entry = disputes.setdefault(
            case_id,
            {"case_id": case_id, "verdicts": [], "resolved": False},
        )
        known = {str(item.get("verdict")) for item in entry["verdicts"]}
        if before not in known:
            entry["verdicts"].append({"verdict": before, "source": "先前记录（人工）"})
        if verdict not in known:
            entry["verdicts"].append({"verdict": verdict, "source": source})
        entry["resolved"] = False
        # Keep the earlier verdict standing: the newer sheet does not silently win.
        previous[case_id] = before

    reviewed = sorted(set(previous) | set(verdicts))
    known_ids = sorted(set(verdicts))
    a_ids = [
        item["case"].case_id for item in review_items(json.loads(SHEET_SOURCE.read_text(encoding="utf-8")))
        if item["case"].group == "known"
    ]
    b_ids = [
        item["case"].case_id for item in review_items(json.loads(SHEET_SOURCE.read_text(encoding="utf-8")))
        if item["case"].group != "known"
    ]

    merged = {
        "_note": existing.get("_note")
        or "Authoritative record of human verdicts for G-13. Never infer a human verdict "
        "from a judge or a keyword metric.",
        "reviewer": reviewer,
        "recorded_at": today,
        "scope": {
            "a_reviewed": sum(1 for case_id in known_ids if case_id in a_ids),
            "a_total": len(a_ids),
            "b_reviewed": sum(1 for case_id in known_ids if case_id in b_ids),
            "b_total": len(b_ids),
            "basis": source,
        },
        "verdicts": [
            {
                "case_id": case_id,
                "verdict": previous.get(case_id) or verdicts[case_id],
                "note": notes.get(case_id, ""),
            }
            for case_id in reviewed
        ],
    }
    if disputes:
        merged["disputes"] = list(disputes.values())
    return merged, conflicts


def main(path: Path | str) -> int:
    items = review_items(json.loads(SHEET_SOURCE.read_text(encoding="utf-8")))
    verdicts = read_sheet(path, items)
    existing = json.loads(HUMAN.read_text(encoding="utf-8"))
    merged, conflicts = merge(
        existing,
        verdicts,
        reviewer=str(existing.get("reviewer") or "项目所有者"),
        source=f"`{Path(path).name}`（{date.today().isoformat()} 填写的抽检单）",
        today=date.today().isoformat(),
    )
    HUMAN.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"读入 {len(verdicts)} 条判定，写入 {HUMAN.name}")
    if conflicts:
        print(f"发现 {len(conflicts)} 处与已有记录冲突（已保留双方，未覆盖）：")
        for line in conflicts:
            print(f" - {line}")
        print("这些案例在 human_review.json 的 disputes 里，需复核人确认以哪个为准。")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("用法：python experiments/memory/import_human_review.py <填好的抽检单.md>")
    sys.exit(main(sys.argv[1]))
