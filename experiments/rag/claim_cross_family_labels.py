"""Cross-family labels for the frozen claim holdout (G-23).

G-23's bar has four parts, and the quality part cannot be met while the labels, the
claim text and the verifier all come from one model family. The cheap way to remove
the label bias is to have a *different* family read the same claims and the same
cited spans, blind, and then compare three things:

* how the cross-family rater scores against the frozen labels;
* how the local verifier scores against the frozen labels;
* where the two raters **agree with each other but disagree with the frozen label**.

The third set is the point. A frozen label that two independent families both
reject is a label defect, not a model error, and those are exactly the cases the
same-family experiment could never surface.

What this cannot deliver: latency and cost for the cross family. A pasted answer
carries no timing and no billing, so G-23's `p50 <= 2s` and cost-record conditions
stay unmet by this path, and the report says so instead of guessing.

Nothing here infers a label from the deterministic gate; that arm is reported
alongside as a third opinion, not as truth.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag.claim_holdout_eval import build_fixture
from experiments.rag.claim_llm_holdout import VERIFIER_SYSTEM, build_prompt

PROMPT_PATH = Path(__file__).with_name("CLAIM_CROSS_FAMILY_PROMPT.md")
VERDICTS_PATH = Path(__file__).with_name("claim_cross_family_verdicts.json")
REPORT_PATH = Path(__file__).with_name("CLAIM_CROSS_FAMILY_RESULTS.md")
LOCAL_RESULTS = Path(__file__).with_name("claim_llm_holdout_results.json")

PER_CATEGORY = 10
STATUSES = {"supported", "partial", "unsupported"}
# Same rate card the local cost estimate uses, so the reports are comparable.
LOCAL_FAMILY = "deepseek-flash"


def sample(per_category: int = PER_CATEGORY) -> list[Any]:
    """A deterministic, stratified sample: ``per_category`` cases from each category.

    Deterministic because a re-derived number that silently changes its sample is
    not comparable, and stratified because a uniform random draw of 200 would leave
    small categories with one or two cases and unusable per-category numbers.
    """

    _, cases = build_fixture()
    by_category: dict[str, list[Any]] = {}
    for case in cases:
        by_category.setdefault(case.category, []).append(case)

    picked: list[Any] = []
    for category in sorted(by_category):
        items = sorted(by_category[category], key=lambda case: case.case_id)
        ordered = sorted(
            items,
            key=lambda case: hashlib.sha256(f"cross-family:{case.case_id}".encode()).hexdigest(),
        )
        picked.extend(ordered[:per_category])
    return sorted(picked, key=lambda case: case.case_id)


def build_cases(sample_cases: Sequence[Any]) -> list[dict[str, Any]]:
    """The blind payload: claim plus the text of its cited spans, no label."""

    sources, _ = build_fixture()
    catalog = {source.source_id: source for source in sources}
    rows = []
    for case in sample_cases:
        cited = [catalog[source_id] for source_id in case.claim.citations if source_id in catalog]
        rows.append(
            {
                "case_id": case.case_id,
                "claim": case.claim.text,
                "cited_sources": [
                    {
                        "source_id": source.source_id,
                        "text": source.text,
                        "valid_from": source.valid_from,
                        "valid_to": source.valid_to,
                    }
                    for source in cited
                ],
            }
        )
    return rows


def render_prompt(sample_cases: Sequence[Any]) -> str:
    payload = build_cases(sample_cases)
    lines = [
        "# G-23 跨家族判定 · 单块版（贴给 Astra）",
        "",
        "由 `experiments/rag/claim_cross_family_labels.py` 生成，**不要手工改**。",
        "",
        f"- 案例数：**{len(payload)}**（10 个类别 × {PER_CATEGORY} 条，固定分层抽样自 200 条冻结留出集）",
        "- 每条只给「断言」和它引用的来源原文，**不给期望标签**，也不给本地模型的判定。",
        "- 同一条案例在不同家族之间应当得出同样的结论；如果你和本地模型的判定不同，那正是要找的东西。",
        "",
        "## 用法",
        "",
        "1. 复制下面指令 + JSON 代码块，整段发给 Codex 的 Astra。",
        "2. 把它回的 JSON 存成 `experiments/rag/claim_cross_family_verdicts.json`。",
        "3. 回来跑 `python experiments/rag/claim_cross_family_labels.py --score`。",
        "",
        "## 指令（复制这一句）",
        "",
        "> 你是严格的证据审查员。下面 JSON 中每条 case 有 `claim`（待判定的断言）和"
        "`cited_sources`（它引用的来源原文）。判断**引用的来源是否支持这个断言**。"
        "`supported`：断言里的每个数字、单位、作用域、极性、时间窗都与原文一致；"
        "`partial`：主题相关但上述细节无法全部确认；"
        "`unsupported`：原文与断言矛盾、指向别的服务、或根本没有断言所说的值。"
        "**只依据给出的来源判断，不要引入外部知识，不要猜测。**"
        "只输出 JSON：`{\"judge\": \"<你的模型名>\", \"verdicts\": [{\"case_id\": \"\", \"status\": \"supported|partial|unsupported\", \"reason\": \"简短英文原因\"}]}`，"
        f"{len(payload)} 条都要有。",
        "",
        "---",
        "",
        "```json",
        json.dumps(payload, ensure_ascii=False, indent=1),
        "```",
        "",
    ]
    return "\n".join(lines)


def load_verdicts(path: Path | str, expected_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Read the pasted verdicts, refusing anything incomplete or ambiguous."""

    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = payload.get("verdicts") or []
    verdicts: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    for entry in entries:
        case_id = str(entry.get("case_id", "")).strip()
        status = str(entry.get("status", "")).strip().lower()
        if not case_id:
            problems.append("有一条判定缺少 case_id")
            continue
        if case_id in verdicts:
            problems.append(f"`{case_id}`: 重复判定")
            continue
        if status not in STATUSES:
            problems.append(f"`{case_id}`: 非法状态 `{status}`")
            continue
        verdicts[case_id] = {"status": status, "reason": str(entry.get("reason", "")).strip()[:120]}
    missing = [case_id for case_id in expected_ids if case_id not in verdicts]
    extra = [case_id for case_id in verdicts if case_id not in set(expected_ids)]
    if missing:
        problems.append(f"缺 {len(missing)} 条：{', '.join(missing[:8])}{' …' if len(missing) > 8 else ''}")
    if extra:
        problems.append(f"多出 {len(extra)} 条不在样本里：{', '.join(extra[:8])}")
    if problems:
        raise SystemExit("判定文件不可用：\n  " + "\n  ".join(problems))
    return verdicts


def local_verdicts() -> dict[str, dict[str, Any]]:
    """The saved same-family verifier arm, keyed by case id."""

    if not LOCAL_RESULTS.exists():
        return {}
    payload = json.loads(LOCAL_RESULTS.read_text(encoding="utf-8"))
    return {
        row["case_id"]: {"status": row["predicted"], "reason": row.get("reason", "")}
        for row in payload.get("rows", [])
        if row.get("arm") == "llm"
    }


def _rates(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    positives = [row for row in rows if row["expected"] == "supported"]
    negatives = [row for row in rows if row["expected"] != "supported"]
    return {
        "cases": total,
        "status_accuracy": round(sum(row["correct"] for row in rows) / total, 4),
        "unsupported_false_accept": round(
            sum(1 for row in negatives if row["predicted"] == "supported") / max(1, len(negatives)), 4
        ),
        "supported_recall": round(
            sum(1 for row in positives if row["predicted"] == "supported") / max(1, len(positives)), 4
        ),
        "review_routed": round(
            sum(1 for row in rows if row["predicted"] == "partial") / total, 4
        ),
    }


def score(
    verdicts: dict[str, dict[str, Any]],
    sample_cases: Sequence[Any],
    local: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    expected = {case.case_id: case.expected for case in sample_cases}
    category = {case.case_id: case.category for case in sample_cases}
    # ``local`` is injectable so the scoring rules can be tested without depending on
    # whichever paid run happens to be saved on disk.
    local = local_verdicts() if local is None else local

    cross_rows = [
        {
            "case_id": case_id,
            "category": category[case_id],
            "expected": expected[case_id],
            "predicted": entry["status"],
            "reason": entry.get("reason", ""),
            "correct": entry["status"] == expected[case_id],
        }
        for case_id, entry in verdicts.items()
    ]

    local_rows = [
        {
            "case_id": cross["case_id"],
            "category": cross["category"],
            "expected": cross["expected"],
            "predicted": local[cross["case_id"]]["status"],
            "correct": local[cross["case_id"]]["status"] == cross["expected"],
        }
        for cross in cross_rows
        if cross["case_id"] in local
    ]

    agreement = [
        cross for cross in cross_rows
        if cross["case_id"] in local and local[cross["case_id"]]["status"] == cross["predicted"]
    ]
    both_wrong = [
        cross for cross in cross_rows
        if cross["case_id"] in local
        and local[cross["case_id"]]["status"] == cross["predicted"]
        and cross["predicted"] != cross["expected"]
    ]
    disagree = [
        cross for cross in cross_rows
        if cross["case_id"] in local and local[cross["case_id"]]["status"] != cross["predicted"]
    ]

    by_category: dict[str, dict[str, Any]] = {}
    for name in sorted({row["category"] for row in cross_rows}):
        items = [row for row in cross_rows if row["category"] == name]
        by_category[name] = {
            "cases": len(items),
            "cross_accuracy": round(sum(row["correct"] for row in items) / len(items), 4),
            "local_accuracy": round(
                sum(
                    1 for row in items
                    if row["case_id"] in local and local[row["case_id"]]["status"] == row["expected"]
                ) / len(items), 4
            ),
        }

    return {
        "sample_cases": len(sample_cases),
        "cross": _rates(cross_rows),
        "local": _rates(local_rows) if local_rows else {},
        "agreement_rate": round(len(agreement) / max(1, len(local_rows)), 4),
        "agree_and_wrong": [row["case_id"] for row in both_wrong],
        "disagreements": [
            {
                "case_id": row["case_id"],
                "category": row["category"],
                "expected": row["expected"],
                "cross": row["predicted"],
                "local": local[row["case_id"]]["status"],
            }
            for row in disagree
        ],
        "by_category": by_category,
        "cross_rows": cross_rows,
    }


def render_report(result: dict[str, Any], judge: str, sample_cases: Sequence[Any]) -> str:
    cross, local = result["cross"], result.get("local") or {}
    categories = sorted(result["by_category"])
    lines = [
        "# G-23 · 跨家族标签复核",
        "",
        "由 `experiments/rag/claim_cross_family_labels.py` 生成。",
        "",
        f"- 跨家族判定方：`{judge}`（cross-family）",
        f"- 本地判定方：`{LOCAL_FAMILY}`（same-family as the frozen labels）",
        f"- 样本：**{result['sample_cases']}** 条，10 个类别各 {PER_CATEGORY} 条，"
        "固定分层抽样自 200 条冻结留出集",
        "",
        "## 三方对照",
        "",
        "| 判定方 | 状态准确率 | 不支持误接收 | supported recall | 路由到复核 |",
        "|---|---:|---:|---:|---:|",
    ]
    if local:
        lines.append(
            f"| `{LOCAL_FAMILY}`（同族） | {local['status_accuracy']:.4f} | "
            f"{local['unsupported_false_accept']:.4f} | {local['supported_recall']:.4f} | "
            f"{local['review_routed']:.4f} |"
        )
    lines.append(
        f"| `{judge}`（跨族） | {cross['status_accuracy']:.4f} | "
        f"{cross['unsupported_false_accept']:.4f} | {cross['supported_recall']:.4f} | "
        f"{cross['review_routed']:.4f} |"
    )
    lines += [
        "",
        f"两族判定一致率：**{result['agreement_rate']:.4f}**"
        f"（{result['sample_cases']} 条中逐条状态相同）。",
        "",
        "## 两族一致但与冻结标签不符（最值得看的部分）",
        "",
    ]
    if result["agree_and_wrong"]:
        lines += [
            "| case_id |",
            "|---|",
        ]
        lines += [f"| `{case_id}` |" for case_id in result["agree_and_wrong"]]
        lines += [
            "",
            f"共 {len(result['agree_and_wrong'])} 条。**两套独立判定都指向同一个结论，而冻结标签说相反**——"
            "这更像标签缺陷，而不是模型失手。同族实验无法暴露这一层，因为出题和判题是同一家人。",
        ]
    else:
        lines += ["没有：两族一致的每一条都与冻结标签相符。"]
    lines += ["", "## 两族判定分歧", ""]
    if result["disagreements"]:
        lines += ["| case_id | 类别 | 冻结标签 | 跨族 | 同族 |", "|---|---|---|---|---|"]
        for row in result["disagreements"]:
            lines.append(
                f"| `{row['case_id']}` | {row['category']} | `{row['expected']}` | "
                f"`{row['cross']}` | `{row['local']}` |"
            )
        lines += ["", f"共 {len(result['disagreements'])} 条。分歧处不能取平均，只能逐条看。"]
    else:
        lines += ["零分歧：两族对每条的状态判断完全一致。"]
    lines += [
        "",
        "## 分类别",
        "",
        "| 类别 | 条数 | 跨族准确率 | 同族准确率 |",
        "|---|---:|---:|---:|",
    ]
    for name in categories:
        row = result["by_category"][name]
        lines.append(
            f"| {name} | {row['cases']} | {row['cross_accuracy']:.2f} | {row['local_accuracy']:.2f} |"
        )
    lines += [
        "",
        "## 这份结果能关上 G-23 的哪一半",
        "",
        "- **能关**：标签的「同族偏差」。冻结标签由 DeepSeek 家族写、DeepSeek 家族判；现在有另一个家族独立读了同样的证据，"
        "它的一致性是对标签的独立佐证，它的一致反对则指向标签缺陷。",
        "- **不能关**：`p50 ≤ 2s` 与成本记录。粘贴回来的判定**没有时间戳也没有账单**，"
        "所以跨族的延迟与成本仍然未测，本报告不编这两个数字。",
        "- **不能关**：单一运行的采样噪声。样本是样本，不是总体。",
        "",
        "## 复现",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments\\rag\\claim_cross_family_labels.py          # 生成提示词",
        ".venv-lg\\Scripts\\python.exe experiments\\rag\\claim_cross_family_labels.py --score  # 折算判定",
        ".venv-lg\\Scripts\\python.exe -m pytest -q tests\\test_claim_cross_family.py",
        "```",
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str]) -> int:
    sample_cases = sample()
    if "--score" in argv:
        if not VERDICTS_PATH.exists():
            raise SystemExit(f"缺少判定文件：{VERDICTS_PATH.name}（先把 Astra 的 JSON 存进来）")
        payload = json.loads(VERDICTS_PATH.read_text(encoding="utf-8"))
        judge = str(payload.get("judge") or VERDICTS_PATH.stem)
        verdicts = load_verdicts(VERDICTS_PATH, [case.case_id for case in sample_cases])
        result = score(verdicts, sample_cases)
        REPORT_PATH.write_text(render_report(result, judge, sample_cases), encoding="utf-8")
        summary = {
            key: value
            for key, value in result.items()
            if key not in {"cross_rows", "disagreements", "by_category"}
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print(f"wrote {REPORT_PATH.name}")
        return 0

    PROMPT_PATH.write_text(render_prompt(sample_cases), encoding="utf-8")
    size = PROMPT_PATH.stat().st_size
    print(f"wrote {PROMPT_PATH.name}（{len(sample_cases)} 条，{size / 1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
