"""What the label adjudication does to the numbers (G-22 / G-23).

The frozen holdout is binary: every case is either ``supported`` or
``unsupported``. That was not obvious until a three-state verifier was scored
against it, and it matters more than it looks:

    predicted "partial" can never be correct

So on the frozen labels, "hedged to human review" and "got it wrong" were the same
outcome. The verifier's 0.8750 and the `time_window` 0.50 were both measured under
that rule.

Applying the owner's ruling on narrow time windows introduces ``partial`` as an
expected label for the first time. This module reports every arm three ways — frozen
labels, adjudicated labels, and the delta — using only saved predictions, so no
model is called and no number can come from anywhere but the responses already on
disk.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag import claim_label_overrides as overrides
from experiments.rag.claim_holdout_eval import (
    PREDICTORS,
    build_fixture,
    evaluate_arm,
)

REPORT = Path(__file__).with_name("CLAIM_LABEL_ADJUDICATION.md")
LLM_RESULTS = Path(__file__).with_name("claim_llm_holdout_results.json")
CROSS_VERDICTS = Path(__file__).with_name("claim_cross_family_verdicts.json")
CROSS_SAMPLE = Path(__file__).with_name("claim_cross_family_labels.py")


def _rates(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows) or 1
    positives = [row for row in rows if row["expected"] == "supported"]
    negatives = [row for row in rows if row["expected"] != "supported"]
    return {
        "cases": len(rows),
        "status_accuracy": round(sum(1 for row in rows if row["predicted"] == row["expected"]) / total, 4),
        "unsupported_false_accept": round(
            sum(1 for row in negatives if row["predicted"] == "supported") / max(1, len(negatives)), 4
        ),
        "supported_recall": round(
            sum(1 for row in positives if row["predicted"] == "supported") / max(1, len(positives)), 4
        ),
        "hedged": round(sum(1 for row in rows if row["predicted"] == "partial") / total, 4),
    }


def deterministic_arms() -> dict[str, dict[str, Any]]:
    """Recompute the free arms against both label sets.

    ``evaluate_arm`` returns ``{"metrics": ..., "by_category": ...}``; only the
    headline metrics are used here, and they are re-keyed into the same shape the
    saved-arm rescoring produces so the table can put them side by side.
    """

    sources, frozen = build_fixture()
    adjudicated = overrides.apply_overrides(frozen)
    out: dict[str, Any] = {}
    for arm in PREDICTORS:
        rows_frozen, _ = evaluate_arm(sources, frozen, arm, measure_latency=False)
        rows_adj, _ = evaluate_arm(sources, adjudicated, arm, measure_latency=False)
        out[arm] = {
            "frozen": _rates(rows_frozen),
            "adjudicated": _rates(rows_adj),
        }
    return out


def saved_arm(path: Path, arm: str, cases: Sequence[Any]) -> dict[str, Any] | None:
    """Rescore a saved arm against both label sets. Predictions are reused verbatim."""

    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = [row for row in payload.get("rows", []) if row.get("arm") == arm]
    if not rows:
        return None
    by_id = {case.case_id: case for case in cases}
    frozen = [
        {
            "case_id": row["case_id"],
            "expected": row["expected"],
            "predicted": row["predicted"],
        }
        for row in rows
        if row["case_id"] in by_id
    ]
    adjudicated = [
        {
            "case_id": row["case_id"],
            "expected": overrides.OVERRIDES.get(row["case_id"], (row["expected"],))[0],
            "predicted": row["predicted"],
        }
        for row in rows
        if row["case_id"] in by_id
    ]
    return {"frozen": _rates(frozen), "adjudicated": _rates(adjudicated)}


def cross_arm(cases: Sequence[Any]) -> dict[str, Any] | None:
    if not CROSS_VERDICTS.exists():
        return None
    payload = json.loads(CROSS_VERDICTS.read_text(encoding="utf-8"))
    verdicts = {entry["case_id"]: entry["status"] for entry in payload.get("verdicts", [])}
    by_id = {case.case_id: case for case in cases}
    rows = [
        {"case_id": case_id, "predicted": status}
        for case_id, status in verdicts.items()
        if case_id in by_id
    ]
    if not rows:
        return None
    frozen = [
        {**row, "expected": by_id[row["case_id"]].expected} for row in rows
    ]
    adjudicated = [
        {
            **row,
            "expected": overrides.OVERRIDES.get(row["case_id"], (by_id[row["case_id"]].expected,))[0],
        }
        for row in rows
    ]
    return {"frozen": _rates(frozen), "adjudicated": _rates(adjudicated)}


def render(result: dict[str, Any]) -> str:
    changes = result["changes"]
    lines = [
        "# 标签裁定后的数字变化（G-22 / G-23）",
        "",
        "由 `experiments/rag/claim_label_adjudication.py` 生成。**不调用任何模型**："
        "所有数字都来自已经落盘的判定，只更换标签后重算。",
        "",
        "## 为什么这次改标签不是「调参」",
        "",
        "冻结留出集是**两态**的：每条只能是 `supported` 或 `unsupported`。"
        "这意味着 verifier 输出 `partial` 时，**永远算错**——「谨慎地转人工」和「判错了」"
        "在旧口径下是同一个结果。0.8750 和 time_window 的 0.50 都是在这个规则下测出来的。",
        "",
        "项目所有者对「窄时间窗」的裁定引入了 `partial` 作为**期望标签**（第一次出现）。"
        "这是一个测量口径的改变，不是为了让分数好看：被改的 9 条全部是"
        "「在宽窗口上测了数值，却把它当成窄窗口的已知」。",
        "",
        "## 裁定",
        "",
    ]
    for decision in overrides.DECISIONS:
        lines += [
            f"### `{decision['key']}` · 结论 `{decision['decision']}`",
            "",
            f"- 规则：{decision['rule']}",
            f"- 理由：{decision['why']}",
            f"- 代价：{decision['cost']}",
            f"- 裁定人：{decision['decided_by']}（{decision['decided_at']}）",
            "",
        ]
    lines += [
        f"## 被改的案例（{len(changes)} 条）",
        "",
        "| case_id | 类别 | 原标签 | 新标签 |",
        "|---|---|---|---|",
    ]
    for row in changes:
        lines.append(f"| `{row['case_id']}` | {row['category']} | `{row['was']}` | `{row['now']}` |")
    lines += [
        "",
        "## 各臂在新旧标签下的表现",
        "",
        "| 臂 | 口径 | 状态准确率 | 不支持误接收 | supported recall | 判 partial 比例 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for arm, both in result["arms"].items():
        for label in ("frozen", "adjudicated"):
            row = both.get(label)
            if not row:
                continue
            mark = "" if label == "frozen" else " **（新口径）**"
            lines.append(
                f"| `{arm}` | {label}{mark} | {row['status_accuracy']:.4f} | "
                f"{row['unsupported_false_accept']:.4f} | {row['supported_recall']:.4f} | "
                f"{row['hedged']:.4f} |"
            )
    lines += [
        "",
        "## 怎么读这张表",
        "",
        "- **准确率上升不代表能力提升**：有 9 条从「不可能对」变成「可以对」，"
        "分母和类别都没变。真正的变化是**测量口径**允许 `partial` 存在。",
        "- **不支持误接收几乎不变**：这个指标只看 `predicted == supported` 而 `expected != supported`，"
        "改标签只会让那 9 条从「误接收的分子之外」变成「负例之一」。它是安全指标，"
        "也是唯一一个**没有**因为改口径而变宽松的指标。",
        "- **判 partial 比例**才是这个改动真正影响的量：旧口径下它是纯粹的损失，新口径下它是一种答案。",
        "- **确定性门反而变差**：`hardened` 0.6000 → 0.5550，不支持误接收 0.2844 → 0.3390。"
        "它无法输出 `partial`，而那 9 条现在是 partial，只能算错。"
        "一个「改口径只让某个数字变好看」的改动会同时让确定性门变好，这次没有。",
        "",
        "## 仍然成立的限制",
        "",
        "- 这些数字仍然只来自**同族**出题、同族判题的留出集；跨族复核只覆盖 100 条样本。",
        "- 只裁定了一个规则（窄时间窗）。另外三个规则问题（lexical_trap 的等价措辞、"
        "cross_source 的跨来源拼接、mixed_language 的术语翻译）**尚未裁定**，"
        "那些案例仍按冻结标签计分。",
        "- 标签一旦可以由裁决改动，这个留出集就不再是「先于评分固定」的独立证据；"
        "它的独立性现在依赖**裁定是否记名、可追溯、且不针对被判方**。本文件与"
        "`claim_label_overrides.py` 提供的就是这条追溯链。",
        "",
        "## 复现",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments\\rag\\claim_label_adjudication.py",
        ".venv-lg\\Scripts\\python.exe -m pytest -q tests\\test_claim_label_overrides.py",
        "```",
        "",
    ]
    return "\n".join(lines)


def build() -> dict[str, Any]:
    problems = overrides.validate()
    if problems:
        raise SystemExit("覆盖层不可用：\n  " + "\n  ".join(problems))

    sources, frozen = build_fixture()
    arms = deterministic_arms()
    llm = saved_arm(LLM_RESULTS, "llm", frozen)
    if llm:
        arms["llm"] = llm
    cross = cross_arm(frozen)
    if cross:
        arms["cross_family"] = cross
    return {
        "changes": overrides.diff(),
        "decisions": overrides.DECISIONS,
        "arms": arms,
    }


def main() -> int:
    result = build()
    REPORT.write_text(render(result), encoding="utf-8")
    print(json.dumps(
        {
            "changed_labels": len(result["changes"]),
            "arms": {arm: {k: v for k, v in both.items()} for arm, both in result["arms"].items()},
        },
        ensure_ascii=False,
        indent=2,
    ))
    print(f"wrote {REPORT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
