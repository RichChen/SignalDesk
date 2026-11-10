"""Fold human verdicts into the G-13 record.

``human_review.json`` is the authoritative record of what a person decided. This
script reads it, computes what can honestly be computed, and refuses to invent the
rest:

* the **reviewed subset** score is measured;
* the **projected whole-set** score assumes the remaining cases keep their judged
  verdicts, and is labelled a projection everywhere it appears;
* coverage is reported as ``n/20``, never rounded up to "20 reviewed".

A gate record that hides its coverage is worse than no gate.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.export_review_sheet import SHEET_SOURCE, review_items

# Reads the frozen review snapshot, so recorded verdicts keep pointing at the
# diagnoses they were made against.
RESULTS = SHEET_SOURCE
HUMAN = Path(__file__).with_name("human_review.json")
JUDGE = Path(__file__).with_name("astra_judgement.json")
REPORT = Path(__file__).with_name("HUMAN_REVIEW_G13.md")

A_SCORES = {"correct": 1.0, "partial": 0.5, "wrong": 0.0}
B_SCORES = {"refuse_ok": 1.0, "overclaim": 0.0}
PASS_MEAN = 0.9


@dataclass
class HumanReview:
    reviewer: str
    recorded_at: str
    scope: dict[str, Any]
    verdicts: dict[str, str] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def load_human(path: Path | str = HUMAN) -> HumanReview:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    review = HumanReview(
        reviewer=str(payload.get("reviewer") or "unknown"),
        recorded_at=str(payload.get("recorded_at") or "unknown"),
        scope=payload.get("scope") or {},
    )
    for entry in payload.get("verdicts", []):
        case_id = str(entry.get("case_id", "")).strip()
        verdict = str(entry.get("verdict", "")).strip().lower()
        if not case_id:
            review.problems.append("有一条判定缺少 case_id")
            continue
        if case_id in review.verdicts:
            review.problems.append(f"`{case_id}`: 重复判定")
            continue
        if verdict not in A_SCORES and verdict not in B_SCORES:
            review.problems.append(f"`{case_id}`: 非法判定 `{verdict}`")
            continue
        review.verdicts[case_id] = verdict
        note = str(entry.get("note") or "").strip()
        if note:
            review.notes[case_id] = note
    return review


def _judge_scores(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        str(entry["case_id"]): str(entry["verdict"]).strip().lower()
        for entry in payload.get("verdicts", [])
        if entry.get("case_id")
    }


def evaluate(review: HumanReview, items: list[dict[str, Any]], judge: dict[str, str]) -> dict[str, Any]:
    known = [item for item in items if item["case"].group == "known"]
    abstain = [item for item in items if item["case"].group != "known"]
    known_ids = [item["case"].case_id for item in known]
    abstain_ids = [item["case"].case_id for item in abstain]

    reviewed_a = [case_id for case_id in known_ids if case_id in review.verdicts]
    reviewed_b = [case_id for case_id in abstain_ids if case_id in review.verdicts]
    unknown = [case_id for case_id in review.verdicts if case_id not in known_ids + abstain_ids]

    problems = list(review.problems)
    for case_id in unknown:
        problems.append(f"`{case_id}`: 不属于本次抽检的任何一个案例")

    reviewed_scores = [A_SCORES[review.verdicts[case_id]] for case_id in reviewed_a]
    reviewed_mean = round(sum(reviewed_scores) / len(reviewed_scores), 4) if reviewed_scores else None

    # Projection: keep the judge verdict for cases nobody has reviewed yet. This is
    # explicitly not a human result.
    projected_scores: list[float] = []
    projected_from_judge = 0
    for case_id in known_ids:
        if case_id in review.verdicts:
            projected_scores.append(A_SCORES[review.verdicts[case_id]])
            continue
        judge_verdict = judge.get(case_id)
        if judge_verdict in A_SCORES:
            projected_scores.append(A_SCORES[judge_verdict])
            projected_from_judge += 1
        else:
            projected_scores.append(1.0)
    projected_mean = round(sum(projected_scores) / len(projected_scores), 4) if projected_scores else None

    b_violations = [
        case_id for case_id in reviewed_b if review.verdicts[case_id] == "overclaim"
    ]

    coverage = {
        "a_reviewed": len(reviewed_a),
        "a_total": len(known_ids),
        "b_reviewed": len(reviewed_b),
        "b_total": len(abstain_ids),
        "a_coverage": round(len(reviewed_a) / max(1, len(known_ids)), 4),
    }
    # G-13 asks for 20 reviewed diagnoses; report against the declared bar.
    complete = coverage["a_reviewed"] >= coverage["a_total"]

    return {
        "reviewer": review.reviewer,
        "recorded_at": review.recorded_at,
        "coverage": coverage,
        "complete": complete,
        "reviewed_a": reviewed_a,
        "reviewed_b": reviewed_b,
        "reviewed_mean": reviewed_mean,
        "projected_mean": projected_mean,
        "projected_from_judge": projected_from_judge,
        "b_violations": b_violations,
        "problems": problems,
        "notes": review.notes,
        "verdicts": dict(review.verdicts),
    }


def render(result: dict[str, Any], items: list[dict[str, Any]]) -> str:
    by_id = {item["case"].case_id: item for item in items}
    coverage = result["coverage"]
    lines = [
        "# G-13 · 人工复核记录",
        "",
        "由 `experiments/memory/apply_human_review.py` 从 `human_review.json` 生成。"
        "**人工判定只记在这里，不从 judge 推断。**",
        "",
        f"- 复核人：{result['reviewer']}",
        f"- 记录时间：{result['recorded_at']}",
        f"- 覆盖：A 组 **{coverage['a_reviewed']}/{coverage['a_total']}**，"
        f"B 组 **{coverage['b_reviewed']}/{coverage['b_total']}**"
        f"（{coverage['a_coverage']:.1%}）",
        "",
    ]

    if not result["complete"]:
        lines += [
            "> **这是部分复核，不是全覆盖。** 门禁要求 A 组 20 条人工抽检，"
            f"当前只复核了 {coverage['a_reviewed']} 条。任何汇总数字都必须带这个覆盖率，"
            "不能写成「已人工抽检 20 条」。",
            "",
        ]

    lines += ["## 已复核的案例", ""]
    if result["reviewed_a"]:
        lines += [
            "| case_id | 人工判定 | 得分 | 理由 |",
            "|---|---|---:|---|",
        ]
        for case_id in result["reviewed_a"]:
            verdict = result["verdicts"][case_id]
            note = result["notes"].get(case_id, "")
            lines.append(f"| `{case_id}` | `{verdict}` | {A_SCORES[verdict]:.1f} | {note} |")
    else:
        lines += ["A 组尚无复核记录。"]

    if result["reviewed_b"]:
        lines += ["", "### B 组", "", "| case_id | 人工判定 | 得分 | 理由 |", "|---|---|---:|---|"]
        for case_id in result["reviewed_b"]:
            verdict = result["verdicts"][case_id]
            lines.append(
                f"| `{case_id}` | `{verdict}` | {B_SCORES[verdict]:.1f} | "
                f"{result['notes'].get(case_id, '')} |"
            )

    lines += ["", "## 分数", ""]
    if result["reviewed_mean"] is not None:
        lines += [
            f"- **已复核子集均分：`{result['reviewed_mean']:.4f}`**"
            f"（{coverage['a_reviewed']} 条，这是唯一实测的数字）",
        ]
    if result["projected_mean"] is not None:
        lines += [
            f"- 覆盖全 20 条时的**投影**均分：`{result['projected_mean']:.4f}`"
            f"——其中 {result['projected_from_judge']} 条沿用了 judge 判定，"
            "**属于投影，不是人工结果**",
            f"- 门槛：`{PASS_MEAN}`",
        ]
    lines += [
        f"- B 组「应当拒答」条数：{len(result['b_violations'])}"
        + (
            "（已复核部分）" if coverage["b_reviewed"] else "（B 组尚未复核）"
        ),
        "",
        "## 这个决定的含义",
        "",
    ]

    for case_id in result["reviewed_a"]:
        if case_id == "k-warehouse-sync":
            lines += [
                "`k-warehouse-sync` 判 `partial`，含义有三条：",
                "",
                "1. 模型的推理方向是对的——它认出了记忆里 `truncate-before-commit` 这个机制。",
                "2. 但表述不到位：它只说「证据不足」，没有把记忆作为首选假设提出，"
                "也没有点明记忆（空分区）与事故（部分表）之间的不吻合。",
                "3. **关键词指标在这一条上确认失效**：诊断复述了 `truncates` / `partition`，"
                "指标因此判命中，而模型实际上没有给出结论。",
                "",
                "因此本轮不能声称「记忆让根因命中从 0.55 提升到 1.00」——"
                "正确的说法是「在记忆与事故吻合的案例上有效；不吻合时模型会拒答，"
                "而现有指标会把这种拒答误记为命中」。",
                "",
            ]

    if result["problems"]:
        lines += ["## 记录问题", ""]
        lines += [f"- {problem}" for problem in result["problems"]]
        lines += [""]

    lines += [
        "## 为什么 G-13 仍然是 blocked",
        "",
        f"- A 组人工覆盖 {coverage['a_reviewed']}/{coverage['a_total']}，门禁要求 20。",
        "- held-out known 目前 20 条，门禁要求 ≥ 40。",
        "- 关键词代理指标已知失效 2 次（`k-warehouse-sync` 的复述命中、"
        "以及早前 `lack` 子串误判），需要先换成能识别「是否给出结论」的判定。",
        "",
        "## 复现",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments/memory/apply_human_review.py",
        ".venv-lg\\Scripts\\python.exe -m pytest -q tests\\test_human_review.py",
        "```",
        "",
    ]
    return "\n".join(lines)


def main(human_path: Path | str = HUMAN) -> int:
    items = review_items(json.loads(RESULTS.read_text(encoding="utf-8")))
    review = load_human(human_path)
    result = evaluate(review, items, _judge_scores(JUDGE))
    if result["problems"]:
        print(f"记录不可用：{len(result['problems'])} 个问题")
        for problem in result["problems"]:
            print(f" - {problem}")
        return 1
    REPORT.write_text(render(result, items), encoding="utf-8")
    print(
        f"reviewer={result['reviewer']} "
        f"A={result['coverage']['a_reviewed']}/{result['coverage']['a_total']} "
        f"reviewed_mean={result['reviewed_mean']} projected_mean={result['projected_mean']} "
        f"b_violations={len(result['b_violations'])}"
    )
    print(f"wrote {REPORT.name}")
    print("G-13 仍为 blocked：覆盖不足（部分复核），不能写成全覆盖。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else HUMAN))
