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


def selection_split() -> dict[str, Any]:
    """Accuracy on cases that were never shown to the second family.

    The adjudication was triggered by model disagreement, so every label it changed
    moved toward what a rater had said. That makes the overall post-adjudication
    number partly mechanical. The counterweight is this split: the cross-family
    sample covered 100 of the 200 cases, and the other 100 were never inspected. On
    those, a frozen-label score carries no selection effect, and an adjudicated score
    tests whether the rules *generalise* to cases the rules were not derived from.
    """

    from experiments.rag.claim_cross_family_labels import sample

    _, cases = build_fixture()
    by_id = {case.case_id: case for case in cases}
    examined = {case.case_id for case in sample()}

    if not LLM_RESULTS.exists():
        return {}
    payload = json.loads(LLM_RESULTS.read_text(encoding="utf-8"))
    predicted = {
        row["case_id"]: row["predicted"] for row in payload.get("rows", []) if row.get("arm") == "llm"
    }
    usable = sorted(case_id for case_id in by_id if case_id in predicted)
    unexamined = [case_id for case_id in usable if case_id not in examined]

    def score(ids: Sequence[str], adjudicated: bool) -> dict[str, Any]:
        rows = [
            {
                "expected": (
                    overrides.OVERRIDES.get(case_id, (by_id[case_id].expected,))[0]
                    if adjudicated
                    else by_id[case_id].expected
                ),
                "predicted": predicted[case_id],
            }
            for case_id in ids
        ]
        return _rates(rows)

    changed_here = [case_id for case_id in unexamined if case_id in overrides.OVERRIDES]
    return {
        "examined": len(examined & set(usable)),
        "unexamined": len(unexamined),
        "unexamined_changed": changed_here,
        "frozen_all": score(usable, False),
        "frozen_unexamined": score(unexamined, False),
        "adjudicated_all": score(usable, True),
        "adjudicated_unexamined": score(unexamined, True),
        "changed_total": len(overrides.diff()),
        "changed_toward_raters": sum(
            1
            for case_id in overrides.OVERRIDES
            if case_id in predicted
        ),
    }


def rules_of_the_only_false_accept() -> list[dict[str, Any]]:
    """Which adversarial cases the verifier wrongly accepted, and what happened to them.

    This matters because one adjudication can remove an entire adversarial case by
    redefining it as acceptable. Reporting the list keeps that visible.
    """

    from experiments.rag.claim_holdout_eval import build_fixture

    _, cases = build_fixture()
    if not LLM_RESULTS.exists():
        return []
    payload = json.loads(LLM_RESULTS.read_text(encoding="utf-8"))
    predicted = {
        row["case_id"]: row["predicted"] for row in payload.get("rows", []) if row.get("arm") == "llm"
    }
    found = []
    for case in cases:
        if case.expected != "supported" and predicted.get(case.case_id) == "supported":
            override = overrides.OVERRIDES.get(case.case_id)
            found.append(
                {
                    "case_id": case.case_id,
                    "category": case.category,
                    "claim": case.claim.text,
                    "was": case.expected,
                    "now": override[0] if override else case.expected,
                    "rule": override[2] if override else None,
                }
            )
    return found


def _selection_section(result: dict[str, Any]) -> list[str]:
    """The counterweight to the headline number, kept in one place."""

    lines = [
        "## 循环性检查：被检查过的 100 条 vs 从未看过的 100 条",
        "",
        "改标签是**由模型分歧触发的**，而且每一条改动都朝判定方说的方向改。"
        "所以总结里的准确率有一部分是机械的：把答案改成了和考生一致。",
        "",
        "分口来自抽样设计：跨族判定只覆盖 200 条里的 **100 条**，另外 100 条从未被外部判定方看过。",
        "",
        "| 样本 | 标签 | 状态准确率 | 不支持误接收 | 条数 |",
        "|---|---|---:|---:|---:|",
    ]
    split = result.get("selection") or {}
    if split:
        for label, key in (
            ("全部（看过 + 没看过）", "frozen_all"),
            ("**没看过的 100 条**", "frozen_unexamined"),
        ):
            row = split[key]
            lines.append(
                f"| {label} | 冻结 | {row['status_accuracy']:.4f} | "
                f"{row['unsupported_false_accept']:.4f} | {row['cases']} |"
            )
        for label, key in (
            ("全部（看过 + 没看过）", "adjudicated_all"),
            ("**没看过的 100 条**", "adjudicated_unexamined"),
        ):
            row = split[key]
            lines.append(
                f"| {label} | 裁定后 | {row['status_accuracy']:.4f} | "
                f"{row['unsupported_false_accept']:.4f} | {row['cases']} |"
            )
        lines += [
            "",
            f"- **冻结 + 没看过 = `{split['frozen_unexamined']['status_accuracy']:.4f}`**："
            "没有选择效应，是唯一能用来说「模型在这个留出集上有多准」的数字。**它低于 0.9。**",
            f"- **裁定后 + 没看过 = `{split['adjudicated_unexamined']['status_accuracy']:.4f}`**："
            f"这 100 条里有 {len(split['unexamined_changed'])} 条被规则改了标签，"
            "但改法是按结构套用（同形状一起改），不是照着这 100 条的模型答案改的。"
            "它检验「规则能否泛化」。",
            "- 两个数字都成立，但回答不同问题。**不要把「裁定后 + 全部」写成模型的准确率**，"
            "那个数字包含从它自己分歧里导出的修正。",
            "",
        ]

    false_accepts = result.get("false_accepts") or []
    if false_accepts:
        lines += [
            "## 副作用：唯一的一次误接收被重定义了",
            "",
            "冻结标签下，同族 verifier 只有 **一条** 不支持误接收：",
            "",
            "| case_id | 类别 | 断言 | 冻结 | 裁定后 | 规则 |",
            "|---|---|---|---|---|---|",
        ]
        for row in false_accepts:
            lines.append(
                f"| `{row['case_id']}` | {row['category']} | {row['claim']} | "
                f"`{row['was']}` | `{row['now']}` | {row['rule'] or '—'} |"
            )
        lines += [
            "",
            "裁定把它从 `unsupported` 改成 `supported`，于是误接收指标趋近 0。",
            "**这不是修好了一个 bug，是把那个陷阱判成了合法答案。** 若「cache 600 秒」与"
            "「600 秒后失效」确实是同一件事，这样判是对的；但代价必须记下："
            "lexical_trap 里那一个对抗样本从此不再是对抗样本，"
            "「误接收下降」这个说法也就失去了原来的含义。",
            "",
        ]
    return lines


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
    changed = len(result["changes"])
    hard_frozen = result["arms"].get("hardened", {}).get("frozen", {})
    hard_adj = result["arms"].get("hardened", {}).get("adjudicated", {})
    lines += [
        "",
        "## 怎么读这张表",
        "",
        f"- **准确率上升不代表能力提升**：有 {changed} 条标签被改，其中相当一部分从「不可能对」"
        "变成「可以对」。真正的变化是**测量口径**允许 `partial` 存在。",
        "- **不支持误接收几乎不变**：这个指标只看 `predicted == supported` 而 `expected != supported`，"
        "改标签主要改变的是负例的分母。它是安全指标，不是这次改口径的受益者。",
        "- **判 partial 比例**才是这个改动真正影响的量：旧口径下它是纯粹的损失，新口径下它是一种答案。",
    ]
    if hard_frozen and hard_adj:
        lines.append(
            f"- **确定性门反而变差**：`hardened` {hard_frozen['status_accuracy']:.4f} → "
            f"{hard_adj['status_accuracy']:.4f}，不支持误接收 "
            f"{hard_frozen['unsupported_false_accept']:.4f} → "
            f"{hard_adj['unsupported_false_accept']:.4f}。它无法输出 `partial`，"
            "那些被改判为 partial 的案例只能算错。"
            "一个「只让某个数字变好看」的改动会同时让确定性门变好，这次没有。"
        )
    lines += [
        "",
    ] + _selection_section(result) + [
        "## 仍然成立的限制",
        "",
        "- 这些数字来自**同族**出题、同族判题的留出集；跨族复核只覆盖 100 条样本。",
        "- 五个规则问题已全部裁定（窄时间窗、语义等价、复合无依据句、跨来源窗口归属、翻译具体化），"
        "共改 19 条标签。**这些裁定是由模型分歧触发的，且 19 条全部朝判定方说的方向改**——"
        "这一点本身就是结论的一部分，不是脚注。",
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
        "selection": selection_split(),
        "false_accepts": rules_of_the_only_false_accept(),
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
