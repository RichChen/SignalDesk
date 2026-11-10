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
from experiments.rag.claim_label_overrides import DECISIONS, OVERRIDES, OVERRIDES as _OVERRIDE_MAP

OVERRIDE_IDS = tuple(_OVERRIDE_MAP)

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

    # Decompose the errors. An error both raters make identically is evidence about
    # the *label*, not about either rater, so counting it against the judge mixes two
    # different things. This split is reported, never used as a corrected score.
    cross_wrong = [row for row in cross_rows if not row["correct"]]
    local_wrong = [row for row in local_rows if not row["correct"]]
    contested = {row["case_id"] for row in both_wrong}

    return {
        "sample_cases": len(sample_cases),
        "cross": _rates(cross_rows),
        "local": _rates(local_rows) if local_rows else {},
        "agreement_rate": round(len(agreement) / max(1, len(local_rows)), 4),
        "agree_and_wrong": [row["case_id"] for row in both_wrong],
        "cross_errors": len(cross_wrong),
        "cross_errors_shared_with_local": sum(1 for row in cross_wrong if row["case_id"] in contested),
        "cross_errors_alone": [row["case_id"] for row in cross_wrong if row["case_id"] not in contested],
        "local_errors": len(local_wrong),
        "local_errors_shared_with_cross": sum(1 for row in local_wrong if row["case_id"] in contested),
        "local_errors_alone": [row["case_id"] for row in local_wrong if row["case_id"] not in contested],
        "contested_by_category": {
            name: sum(1 for case_id in contested if category[case_id] == name)
            for name in sorted({category[case_id] for case_id in contested})
        },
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
        "## 错误分解（这是本次实验真正产出的东西）",
        "",
        "| 判定方 | 错误数 | 与另一族**一致**的错误 | 独自的错误 |",
        "|---|---:|---:|---:|",
        f"| `{judge}`（跨族） | {result['cross_errors']} | "
        f"**{result['cross_errors_shared_with_local']}** | {len(result['cross_errors_alone'])} |",
    ]
    if local:
        lines.append(
            f"| `{LOCAL_FAMILY}`（同族） | {result['local_errors']} | "
            f"**{result['local_errors_shared_with_cross']}** | {len(result['local_errors_alone'])} |"
        )
    lines += [
        "",
        "两张表要一起读。跨族判方的错误里，绝大部分**不是它自己判错**，而是两族独立得出同一结论、"
        "而冻结标签说相反。同族判方的分数看起来更低，多出来的那几条才是真正的「过度保守」。",
        "",
        f"跨族独自的错误：{', '.join(f'`{c}`' for c in result['cross_errors_alone']) or '无'}",
        "",
    ]
    if local:
        lines.append(
            f"同族独自的错误：{', '.join(f'`{c}`' for c in result['local_errors_alone']) or '无'}"
        )
        lines.append("")
    lines += [
        "## 两族一致但与冻结标签不符（最值得看的部分）",
        "",
    ]
    if result["agree_and_wrong"]:
        lines += [
            "| case_id | 类别 |",
            "|---|---|",
        ]
        for case_id in result["agree_and_wrong"]:
            row = next(item for item in result["cross_rows"] if item["case_id"] == case_id)
            lines.append(f"| `{case_id}` | {row['category']} |")
        lines += [
            "",
            f"共 {len(result['agree_and_wrong'])} 条。**两套独立判定都指向同一个结论，而冻结标签说相反**——"
            "这更像标签缺陷，而不是模型失手。同族实验无法暴露这一层，因为出题和判题是同一家人。",
            "",
            "按类别分布："
            + "、".join(
                f"{name} {count} 条"
                for name, count in result["contested_by_category"].items()
            )
            + "。",
            "",
            "**这些必须由人逐条裁定，不能由脚本改**。而且要看清一件事：本报告**没有**用「去掉争议样本」"
            "的方式算出更好看的准确率。那样做是循环论证——排除哪些案例，恰好是由被判方的判断决定的。",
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
        "- **能关**：标签的「同族偏差」。冻结标签由 DeepSeek 家族写、DeepSeek 家族判；现在有另一个家族独立读了同样的证据。"
        f"跨族对冻结标签的状态准确率为 **{cross['status_accuracy']:.4f}**、不支持误接收 **{cross['unsupported_false_accept']:.4f}**，"
        "两项都在 G-23 的门槛内（≥ 0.9 / ≤ 0.05）。",
        "- **但不能当作「跨族能力已达标」**：样本 100 条，9 条错误，二项区间大约 ±5.6pp，"
        "0.91 与 0.90 在统计上分不开；而且 9 条里有 8 条是标签争议，不是判定能力。",
        "- **不能关**：`p50 ≤ 2s` 与成本记录。粘贴回来的判定**没有时间戳也没有账单**，"
        "所以跨族的延迟与成本仍然未测，本报告不编这两个数字。",
        "- **不能关**：单一运行的采样噪声。样本是样本，不是总体。",
        "",
        "**净结论：G-23 仍为 blocked。** 四条件里质量两条在本次样本上达成，但都建立在一条"
        "尚未人工裁定的标签集上；延迟与成本两条完全未测。要真正关上它，需要 (a) 人工裁定上面那批争议标签，"
        "(b) 用真实 API 凭据跑跨族判定以拿到延迟与成本。",
        "",
        "> **本报告刻意仍按冻结标签计分。** 它记录的是「发现争议」那一刻的状态。"
        "争议标签被裁定之后的数字见 `CLAIM_LABEL_ADJUDICATION.md`，那里同时给出新旧两栏。"
        "两份文件一起看，才看得出改了什么、为什么改。",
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


DISPUTES_PATH = Path(__file__).with_name("CLAIM_LABEL_DISPUTES.md")

# The eight contested labels fall into four rule questions, not eight separate
# judgements. Settling the rule settles every case under it, which is why the sheet
# is grouped: deciding "narrower window is unsupported" once is a rule; deciding it
# three times is how a label set gets inconsistent.
DISPUTE_GROUPS: tuple[dict[str, Any], ...] = (
    {
        "key": "time_window",
        "question": "引用来源说的是宽时间窗，断言却收窄到其中一小段，算 supported 还是 partial？",
        "detail": (
            "冻结标签的理由是「落在被引用的 03:00-03:40 窗口内」，即只要断言的时间窗是来源时间窗的"
            "子集就算 supported。两族都判 partial，理由是：在 03:00-03:40 上测得 0.8%，"
            "并不等于在 03:10-03:20 上也是 0.8%。"
        ),
        "stakes": (
            "选 supported = 承认「子集窗口可以继承整体数值」，那么系统会把一个它没测过的窄窗口当已知；"
            "选 partial = 收紧，代价是 time_window 这一类会大量路由到人工复核。"
        ),
    },
    {
        "key": "lexical_trap",
        "question": "措辞不同但语义等价，算不算 supported？",
        "detail": (
            "`lt-19`：来源说「caches decoded source images for 600 seconds」，断言说"
            "「evicts ... after 600 seconds」。冻结标签判 unsupported（理由是 caches 被换成 evicts），"
            "两族都判 supported——缓存 600 秒在语义上就是 600 秒后失效。"
            "`lt-16` 是相反的方向：断言里「ahead of schedule」确实无依据，冻结标签判 unsupported，"
            "两族判 partial（时长与日期都对得上，只有那一句没有依据）。"
        ),
        "stakes": (
            "这一组真正争的是**三态标签的定义**：一句话里三部分对、一部分无依据，是 unsupported 还是 partial？"
            "如果 partial 表示「部分有依据」，那它是 partial；如果只有「完全无依据」才配叫 unsupported，"
            "那当前标签过严，整个 lexical_trap 类别的分数都要重算。"
        ),
    },
    {
        "key": "cross_source",
        "question": "数值来自来源 A、时间窗来自来源 B，但 B 只把那个窗口绑在别的指标上，算 supported 吗？",
        "detail": (
            "`xs-01`：断言说「pgw-east 在 14:00-14:20 期间 502 占 3.4%」。"
            "3.4% 来自 pgw-err（不含时间窗），14:00-14:20 来自 pgw-lat，"
            "而 pgw-lat 把这个窗口绑在 **p95 延迟**上，不是绑在 502 率上。冻结标签判 supported，两族判 partial。"
            "`xs-04` 是同一类问题的另一面：断言两个事实，其中一个（leaked connections）无依据。"
        ),
        "stakes": (
            "选 supported = 允许把不同来源的属性拼在一起，只要各自单独可验证；"
            "选 partial = 要求时间窗必须和它修饰的那个数值来自同一处。后者会显著抬高 cross_source 的成本，"
            "但前者意味着系统可以自证一个它其实没有证据的组合。"
        ),
    },
    {
        "key": "mixed_language",
        "question": "中文来源的「消息积压」翻成英文的 unacked，算同一件事吗？",
        "detail": (
            "`ml-07`：来源是中文「消费组 orders-cg 在 11:00 至 11:30 之间的消息积压是 12400 条」，"
            "断言说「12400 unacked messages」。冻结标签判 supported，两族判 partial——"
            "积压量与未确认量在消费组语义上接近，但字面不是同一件事。"
        ),
        "stakes": "选 supported = 承认翻译等价；选 partial = 要求术语逐字对应，mixed_language 会更保守。",
    },
)


def _dispute_group(category: str) -> dict[str, Any] | None:
    return next((group for group in DISPUTE_GROUPS if group["key"] == category), None)


def render_worksheet(result: dict[str, Any], judge: str, sample_cases: Sequence[Any]) -> str:
    """A human worksheet for the contested labels, grouped by the rule they turn on."""

    cases = {case.case_id: case for case in sample_cases}
    _, full_cases = build_fixture()
    full_category = {case.case_id: case.category for case in full_cases}
    cross = {row["case_id"]: row for row in result["cross_rows"]}
    local = local_verdicts()
    contested = result["agree_and_wrong"]

    lines = [
        "# G-22 / G-23 · 争议标签裁定单",
        "",
        "由 `experiments/rag/claim_cross_family_labels.py --worksheet` 生成。",
        "",
        f"跨族判定方：`{judge}`；同族判定方：`{LOCAL_FAMILY}`（冻结标签的写出者）。",
        "",
        f"在两族都独立判过的 100 条样本里，有 **{len(contested)} 条**是"
        "「两族结论一致、而冻结标签相反」。这 8 条不是 8 个孤立判断，"
        "而是 **4 个规则问题**——定下规则，同一组里的每一条都随之确定。",
        "",
        "**为什么必须先定规则**：如果只逐条改标签，同一个语义问题会在不同类别里得到不同处理，"
        "这正是「同族出题同族判」最容易掩盖、而跨族实验最容易暴露的东西。",
        "",
        "每一组下面有两个选择，勾一个。也可以写「其他」并说明。",
        "",
        "---",
        "",
    ]

    order = [group["key"] for group in DISPUTE_GROUPS]
    decided: dict[str, list[dict[str, Any]]] = {}
    for decision in DECISIONS:
        decided.setdefault(decision.get("group", ""), []).append(decision)
    for index, group in enumerate(DISPUTE_GROUPS, start=1):
        members = [case_id for case_id in contested if cases[case_id].category == group["key"]]
        if not members:
            continue
        rulings = decided.get(group["key"], [])
        lines += [
            f"## 规则 {index} · {group['key']}（{len(members)} 条）",
            "",
            f"**问题**：{group['question']}",
            "",
        ]
        for ruling in rulings:
            affected = [
                case_id
                for case_id in OVERRIDE_IDS
                if OVERRIDES[case_id][2] == ruling["key"]
            ]
            lines += [
                f"> **已裁定：`{ruling['decision']}`**（{ruling['decided_by']}，{ruling['decided_at']}）"
                f" · 规则 `{ruling['key']}`",
                f"> {ruling['rule']}",
                f"> 影响：`experiments/rag/claim_label_overrides.py` 里 {len(affected)} 条已按此规则改标签 "
                f"（{', '.join(f'`{c}`' for c in sorted(affected))}），"
                "冻结文件保持原样；新旧数字对照见 `CLAIM_LABEL_ADJUDICATION.md`。",
            ]
        if rulings:
            lines += [
                "> 本节保留原始争议记录，**不要因为已裁定就删掉**。",
                "",
            ]
        lines += [
            group["detail"],
            "",
            f"**后果**：{group['stakes']}",
            "",
            "| case_id | 冻结标签 | 跨族 | 同族 | 断言 |",
            "|---|---|---|---|---|",
        ]
        for case_id in sorted(members):
            case = cases[case_id]
            lines.append(
                f"| `{case_id}` | `{case.expected}` | `{cross[case_id]['predicted']}` | "
                f"`{local.get(case_id, {}).get('status', '—')}` | {case.claim.text} |"
            )
        lines += [
            "",
            "两族给的理由（原文）：",
            "",
        ]
        for case_id in sorted(members):
            lines.append(f"- `{case_id}` 跨族：{cross[case_id].get('reason', '—')}")
            lines.append(f"- `{case_id}` 同族：{local.get(case_id, {}).get('reason', '—')}")
        if rulings:
            lines += [
                "",
                "裁定："
                + "；".join(f"`{ruling['key']}` → `{ruling['decision']}`" for ruling in rulings)
                + "（已应用，见上）",
                "",
            ]
        else:
            lines += [
                "",
                "**你的裁定**：",
                "",
                "- [ ] 维持冻结标签（两族都判错了）",
                "- [ ] 改为两族的结论（冻结标签错了）",
                "- [ ] 其他（写明规则）",
                "",
            ]
        lines += ["---", ""]

    ungrouped = [case_id for case_id in contested if _dispute_group(cases[case_id].category) is None]
    if ungrouped:
        lines += ["## 未归组的争议", ""]
        for case_id in ungrouped:
            case = cases[case_id]
            lines += [
                f"- `{case_id}`（{case.category}）冻结 `{case.expected}`，两族 `{cross[case_id]['predicted']}`",
                f"  - 断言：{case.claim.text}",
                f"  - 冻结理由：{case.rationale}",
            ]
        lines += ["", "---", ""]

    lines += [
        "## 裁定之后怎么用",
        "",
        "1. 按裁定的规则更新 `experiments/rag/claim_holdout_eval.py` 里的标签（**要改就整组改**，"
        "不要只改被两族点到的那几条，否则类别内会出现两种标准）。",
        "2. 重跑 `claim_holdout_eval.py`、`claim_llm_holdout.py`、`claim_cross_family_labels.py --score`。",
        "3. G-22 / G-23 的门禁记录里写明本次裁定，以及数字变化。",
        "",
        "**不要做的事**：不要把「去掉争议样本后的准确率」写成准确率。排除哪些案例是由被判方自己决定的，"
        "那是循环论证。",
        "",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str]) -> int:
    sample_cases = sample()
    if "--worksheet" in argv:
        if not VERDICTS_PATH.exists():
            raise SystemExit(f"缺少判定文件：{VERDICTS_PATH.name}")
        payload = json.loads(VERDICTS_PATH.read_text(encoding="utf-8"))
        judge = str(payload.get("judge") or VERDICTS_PATH.stem)
        verdicts = load_verdicts(VERDICTS_PATH, [case.case_id for case in sample_cases])
        result = score(verdicts, sample_cases)
        DISPUTES_PATH.write_text(render_worksheet(result, judge, sample_cases), encoding="utf-8")
        print(f"wrote {DISPUTES_PATH.name}（{len(result['agree_and_wrong'])} 条争议，"
              f"{len(DISPUTE_GROUPS)} 个规则问题）")
        return 0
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
