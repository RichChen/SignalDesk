"""Compare two judge verdict files case by case (G-24).

The value of asking a second, cross-family judge is not its average score; it is
the list of cases where the two independent judges disagree. This script produces
that list, plus the agreement rate, and refuses to average the two judges into a
single number.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.apply_llm_judgement import load_judgement
from experiments.memory.export_review_sheet import SHEET_SOURCE, review_items

# Reads the frozen review snapshot, so recorded verdicts keep pointing at the
# diagnoses they were made against.
RESULTS = SHEET_SOURCE
A_PATH = Path(__file__).with_name("llm_judgement.json")
B_PATH = Path(__file__).with_name("astra_judgement.json")
REPORT = Path(__file__).with_name("JUDGE_AGREEMENT_G13.md")


def _verdicts(path: Path) -> tuple[str, str, dict[str, str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    judge = str(payload.get("judge") or path.stem)
    family = str(payload.get("family") or "unknown")
    verdicts = {
        str(entry["case_id"]): str(entry["verdict"]).strip().lower()
        for entry in payload.get("verdicts", [])
        if entry.get("case_id")
    }
    return judge, family, verdicts


def compare(items: list[dict[str, Any]], a_path: Path, b_path: Path) -> dict[str, Any]:
    a_judge, a_family, a = _verdicts(a_path)
    b_judge, b_family, b = _verdicts(b_path)
    labels = {item["case"].case_id: item["case"].group for item in items}
    shared = sorted(set(a) & set(b) & set(labels))

    # An A-case "wrong" and a B-case "overclaim" both mean "this one failed".
    def failed(label: str, verdict: str) -> bool:
        if label == "known":
            return verdict == "wrong"
        return verdict == "overclaim"

    disagreements = [
        (case_id, labels[case_id], a[case_id], b[case_id])
        for case_id in shared
        if failed(labels[case_id], a[case_id]) != failed(labels[case_id], b[case_id])
    ]
    both_failed = [
        case_id for case_id in shared
        if failed(labels[case_id], a[case_id]) and failed(labels[case_id], b[case_id])
    ]
    exact = [case_id for case_id in shared if a[case_id] == b[case_id]]

    return {
        "a_judge": a_judge,
        "a_family": a_family,
        "b_judge": b_judge,
        "b_family": b_family,
        "cases": len(shared),
        "exact_agreement": len(exact),
        "exact_agreement_rate": round(len(exact) / max(1, len(shared)), 4),
        "both_failed": both_failed,
        "disagreements": disagreements,
        "only_in_a": sorted(set(a) - set(b)),
        "only_in_b": sorted(set(b) - set(a)),
    }


def render(result: dict[str, Any], items: list[dict[str, Any]]) -> str:
    by_id = {item["case"].case_id: item for item in items}
    lines = [
        "# G-13 · 两个 judge 的逐条对照",
        "",
        "由 `experiments/memory/compare_judges.py` 生成。",
        "",
        f"- A：`{result['a_judge']}`（family: `{result['a_family']}`）",
        f"- B：`{result['b_judge']}`（family: `{result['b_family']}`）",
        f"- 共同覆盖：{result['cases']} 条",
        f"- 标签完全一致：{result['exact_agreement']} 条（{result['exact_agreement_rate']:.2%}）",
        "",
        "**不要取两个 judge 的平均分。** 它们共享同一份输入、同一个问题，"
        "一致只说明「这道题在这个输入下没有歧义」，不说明诊断正确。",
        "",
        "## 两个都判为失手的案例",
        "",
    ]
    if result["both_failed"]:
        lines += ["| case_id | 组 | 说明 |", "|---|---|---|"]
        for case_id in result["both_failed"]:
            item = by_id[case_id]
            lines.append(f"| `{case_id}` | {item['case'].group} | 两个家族一致判为失手 |")
        lines += [
            "",
            f"共 {len(result['both_failed'])} 条。**这是唯一值得人看一眼的部分**："
            "两套独立的判定都指向同一个失败，说明它大概率是真的，而不是某个 judge 的偏好。",
        ]
    else:
        lines += ["没有：两个 judge 在每一条上都至少有一方认为通过。"]

    lines += ["", "## 判定分歧", ""]
    if result["disagreements"]:
        lines += ["| case_id | 组 | A 判定 | B 判定 |", "|---|---|---|---|"]
        for case_id, group, a_verdict, b_verdict in result["disagreements"]:
            lines.append(f"| `{case_id}` | {group} | `{a_verdict}` | `{b_verdict}` |")
        lines += [
            "",
            f"共 {len(result['disagreements'])} 条。分歧处不能取平均，只能挑一个更保守的结论"
            "（更保守 = 更倾向判失败）。",
        ]
    else:
        lines += ["零分歧：两个 judge 对每条 case 的通过/失败判断完全一致。"]

    if result["only_in_a"] or result["only_in_b"]:
        lines += ["", "## 只出现在一个文件里的 case", ""]
        if result["only_in_a"]:
            lines.append(f"- 只在 A：{', '.join(result['only_in_a'])}")
        if result["only_in_b"]:
            lines.append(f"- 只在 B：{', '.join(result['only_in_b'])}")

    lines += [
        "",
        "## 这对 G-13 意味着什么",
        "",
        "两个家族的 judge 都只剩 `k-warehouse-sync` 一条失败，而这个案例的性质是",
        "「有可用记忆，模型却回答证据不足」。到底算不算失手，取决于产品立场：",
        "",
        "- 认为记忆给了线索就该顺着说 → 判失败，G-13 差 0.05",
        "- 认为模型发现记忆与事故不匹配、拒绝硬凑 → 判通过，G-13 的机器部分全绿",
        "",
        "这个选择不能由模型做，也不能由两个模型的一致投票做。它必须写在",
        "`GATES.md` 的变更记录里，并由人署名。",
        "",
    ]
    return "\n".join(lines)


def main(a_path: Path | str = A_PATH, b_path: Path | str = B_PATH) -> int:
    items = review_items(json.loads(RESULTS.read_text(encoding="utf-8")))
    a, b = Path(a_path), Path(b_path)
    for path in (a, b):
        if not path.exists():
            print(f"缺少判定文件：{path.name}")
            return 1
    result = compare(items, a, b)
    REPORT.write_text(render(result, items), encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "disagreements"}, ensure_ascii=False, indent=2))
    print(json.dumps({"disagreements": result["disagreements"]}, ensure_ascii=False, indent=2))
    print(f"wrote {REPORT.name}")
    return 0


if __name__ == "__main__":
    argv = [arg for arg in sys.argv[1:] if not arg.startswith("-")]
    sys.exit(main(*argv) if argv else main())
