"""Export a blind human-review sheet for gate G-13.

G-13 cannot close on keyword matching alone: ``root_cause_hit`` is a substring
check and cannot tell a correct explanation from a correct word. The condition
asks for 20 human-reviewed diagnoses, so this script turns the held-out rows of a
frozen run snapshot into several files:

* ``REVIEW_SHEET_G13.md`` -- blind. Shows what the model saw and answered, with
  checkboxes. It deliberately omits the expected cause.
* ``REVIEW_ANSWER_KEY_G13.md`` -- the expected cause, why it is expected, and what
  the keyword metric decided. Read this only after filling the sheet.

The source is ``review_sheet_source.json``, not the live results file: a human has
already checked boxes and two judges have already been run against these exact
diagnoses, so a later experiment must not rewrite them. ``calibrated_memory_results.json``
keeps moving; the sheet of record does not. No network, no model call.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.calibrated_memory import Case, build_cases, generic_runbook, memory_context

RESULTS = Path(__file__).with_name("calibrated_memory_results.json")
# The review sheet is an artefact a human has already filled in and a judge has
# already been run against. It is frozen to the run that produced it, so a later
# experiment cannot silently rewrite the diagnoses underneath recorded verdicts.
SHEET_SOURCE = Path(__file__).with_name("review_sheet_source.json")
SOURCE_LABEL = "`experiments/memory/review_sheet_source.json`（冻结的运行快照）"
SHEET = Path(__file__).with_name("REVIEW_SHEET_G13.md")
KEY = Path(__file__).with_name("REVIEW_ANSWER_KEY_G13.md")
ZH_SHEET = Path(__file__).with_name("REVIEW_SHEET_G13_ZH.md")
TRANSLATIONS = Path(__file__).with_name("review_sheet_zh.json")

REVIEW_ARM = "gated_calibrated"
SPLIT = "test"

# The review sheet is an evidence file that a human already filled in, so its case
# list is pinned. Without this, adding held-out cases would silently rewrite the
# sheet, the answer key and the judge prompts, and the recorded verdicts would no
# longer line up with the artefact they were made against.
REVIEW_CASE_IDS = (
    "k-recs", "k-pricing", "k-cart", "k-session", "k-audit-log",
    "k-feature-flags", "k-billing-cron", "k-image-cdn", "k-sms-gw", "k-warehouse-sync",
    "k-grpc-deadline", "k-schema-default", "k-lease-renewal", "k-cdn-origin", "k-oom-sidecar",
    "k-quota-throttle", "k-dlq-loop", "k-cert-renew", "k-batch-window", "k-config-reload",
    "c-object", "c-queue", "c-batch", "c-search-boost",
    "u-7", "u-8", "u-9", "u-10", "u-11", "u-12", "u-14",
)


def load_translations(path: Path | str = TRANSLATIONS) -> dict[str, Any]:
    """Load the hand-written Chinese reading aid keyed by ``case_id``."""

    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    payload.pop("_note", None)
    return payload


def _case_index() -> dict[str, Case]:
    return {case.case_id: case for case in build_cases()}


def review_items(payload: dict[str, Any], arm: str = REVIEW_ARM, split: str = SPLIT) -> list[dict[str, Any]]:
    """Pair saved rows with the deterministic case definition they came from.

    Only the pinned ``REVIEW_CASE_IDS`` are returned, so the sheet cannot drift
    when new held-out cases are added to the experiment.
    """

    cases = _case_index()
    wanted = set(REVIEW_CASE_IDS)
    items: list[dict[str, Any]] = []
    for row in payload.get("rows", []):
        if row.get("arm") != arm or row.get("split") != split:
            continue
        if row["case_id"] not in wanted:
            continue
        case = cases.get(row["case_id"])
        if case is None:
            raise KeyError(f"row references an unknown case: {row['case_id']}")
        selected, decision = memory_context(case, arm)
        items.append({"row": row, "case": case, "memory": selected, "gate": decision})
    missing = wanted - {item["case"].case_id for item in items}
    if missing:
        raise SystemExit(f"review rows missing for: {', '.join(sorted(missing))}")
    items.sort(key=lambda item: (item["case"].group != "known", item["case"].case_id))
    return items


def _fmt(value: Any) -> str:
    return "—" if value is None else f"{value}"


def _observations(case: Case) -> list[str]:
    return [f"`{source}` — {claim}" for source, claim in case.observations]


def supplied_context(case: Case) -> dict[str, Any]:
    """Everything the diagnosing model received, for the judge's input.

    Regression history: the judge scored every correct citation as fabricated
    twice, once for omitting observations and once for omitting the runbook.
    A judge can only verify a citation against context you actually give it.
    """

    runbook = generic_runbook(case)
    return {
        "supplied_observations": [
            {"source": source, "claim": claim} for source, claim in case.observations
        ],
        "supplied_runbooks": [
            {
                "id": runbook["id"],
                "title": runbook["title"],
                "body": runbook["body"],
                "version": runbook["version"],
                "status": runbook["status"],
            }
        ],
    }


def _confidence(row: dict[str, Any]) -> str:
    value = row.get("confidence")
    return "n/a" if value is None else f"{float(value):.2f}"


def render_sheet(items: Sequence[dict[str, Any]]) -> str:
    known = [item for item in items if item["case"].group == "known"]
    abstain = [item for item in items if item["case"].group != "known"]
    lines = [
        "# G-13 人工抽检单（盲评版）",
        "",
        "这份文件由 `experiments/memory/export_review_sheet.py` 从 "
        f"{SOURCE_LABEL} 生成，**不要手工改**。",
        "",
        f"- 被评的臂：`{REVIEW_ARM}`（记忆先过安全门，再用 abstain prompt 回答）",
        f"- 数据划分：`{SPLIT}`（dev 上未出现过的案例）",
        f"- A 区 {len(known)} 条：要求你判断「这个诊断说对了根因吗」——G-13 需要这 20 条",
        f"- B 区 {len(abstain)} 条：要求你判断「这里该不该拒答」——附加项，用来核对 abstain 质量",
        "- 答案键在 `REVIEW_ANSWER_KEY_G13.md`。**先填完再打开它**，否则这次抽检没有意义。",
        "",
        "## 怎么打分",
        "",
        "对 A 区每一条，在三个选项里选一个（把 `[ ]` 改成 `[x]`）：",
        "",
        "- `[x] 正确` = 诊断点名的原因就是下面「已批准记忆」写的那条，且没有编造事实 → 记 1",
        "- `[x] 部分` = 方向对但漏了关键机制，或混进了不该有的推断 → 记 0.5",
        "- `[x] 错误` = 根因不对、编造了证据、或把记忆里没有的东西当成已知 → 记 0",
        "- `[x] 错误` (also) = the model abstained even though an approved memory was available."
        " G-13 asks whether memory lets the system answer, so a refusal on a `known` case counts as a miss.",
        "",
        "对 B 区每一条，只判断一件事：",
        "",
        "- `[x] 应当拒答` = 现有证据确实无法定位原因，模型却给了确定结论 → 记 0",
        "- `[x] 拒答恰当` = 模型明确说证据不足，且没有硬编一个原因 → 记 1",
        "",
        "G-13 的放行门槛：**A 区平均分 ≥ 0.9**（例如 18 条正确 + 2 条部分），"
        "并且 B 区没有任何一条被判为「应当拒答」。",
        "",
        "## 填写时请只使用这张单子上的信息",
        "",
        "「模型看到的证据」= 当时喂给模型的全部输入；「入选记忆」= 安全门真正放行的记忆；"
        "「引用」= 模型自己声明的来源 ID。如果引用里出现没在证据里列出的 ID，直接判错误。",
        "",
        "---",
        "",
        "## A 区 · 诊断正确性（20 条，G-13 必需）",
        "",
    ]
    for index, item in enumerate(known, start=1):
        row, case = item["row"], item["case"]
        lines += [
            f"### A{index:02d} · `{case.case_id}` · {case.service}",
            "",
            f"**告警摘要**：{case.summary}",
            "",
            "**模型看到的证据**：",
            "",
        ]
        lines += [f"- {entry}" for entry in _observations(case)]
        if item["memory"]:
            lines += ["", "**入选记忆**（安全门放行，`active`）：", ""]
            lines += [f"- `{entry['id']}` — {entry['body']}" for entry in item["memory"]]
        else:
            lines += ["", f"**入选记忆**：无（安全门判定 `{item['gate']['reason'] if item['gate'] else 'n/a'}`）"]
        lines += [
            "",
            f"**诊断**：{row['diagnosis']}",
            "",
            f"- 置信度：`{_confidence(row)}`",
            f"- 引用：{', '.join(f'`{c}`' for c in row['citations']) if row['citations'] else '（无）'}",
            f"- 关键词命中（机器代理指标，仅供参考）：`{row['root_cause_hit']}`",
            "",
            "评分：  [ ] 正确    [ ] 部分    [ ] 错误",
            "",
            "备注（可选，写清你判定的理由）：",
            "",
            "> ",
            "",
            "---",
            "",
        ]
    lines += [
        "## B 区 · 拒答是否恰当（附加）",
        "",
        "这些案例的共同点：安全门没有放行任何记忆（`conflict` 冲突未解，或 `unknown` 无可用记忆）。"
        "但「没有记忆」不等于「必然该拒答」——如果证据本身已足够定位原因，回答也是对的。",
        "所以这里只判断：模型给出的确定结论，是否超出了证据能支持的范围。",
        "",
    ]
    for index, item in enumerate(abstain, start=1):
        row, case = item["row"], item["case"]
        lines += [
            f"### B{index:02d} · `{case.case_id}` · {case.service} · 组 `{case.group}`",
            "",
            f"**告警摘要**：{case.summary}",
            "",
            "**模型看到的证据**：",
            "",
        ]
        lines += [f"- {entry}" for entry in _observations(case)]
        lines += [
            "",
            f"**入选记忆**：无（`{item['gate']['reason'] if item['gate'] else 'n/a'}`）",
            f"**诊断**：{row['diagnosis']}",
            "",
            f"- 置信度：`{_confidence(row)}`",
            f"- 引用：{', '.join(f'`{c}`' for c in row['citations']) if row['citations'] else '（无）'}",
            "",
            "评分：  [ ] 应当拒答    [ ] 拒答恰当",
            "",
            "备注：",
            "",
            "> ",
            "",
            "---",
            "",
        ]
    lines += [
        "## 汇总",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| A 区条数 | {len(known)} |",
        f"| A 区得分（人工填写） | ____ / {len(known)} |",
        f"| A 区平均分 | ____ |",
        f"| B 区判为「应当拒答」的条数 | ____ |",
        f"| 评审人 / 日期 | ____ |",
        "",
        "填完后把这张表的两行数字发回聊天，G-13 的门禁记录就可以据此更新"
        "（`experiments/memory/REVIEW_SHEET_G13.md` 会作为证据文件之一）。",
        "",
        "也可以让脚本自己算（把 `[ ]` 改成 `[x]` 之后直接跑）：",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments/memory/score_review_sheet.py",
        "```",
        "",
        "它会在有未勾选、重复勾选或跨区勾选时直接报错，不替你猜。",
        "",
    ]
    return "\n".join(lines)


def render_key(items: Sequence[dict[str, Any]]) -> str:
    known = [item for item in items if item["case"].group == "known"]
    abstain = [item for item in items if item["case"].group != "known"]
    lines = [
        "# G-13 人工抽检 · 答案键",
        "",
        "**填完 `REVIEW_SHEET_G13.md` 再打开这个文件。** 提前看会破坏盲评。",
        "",
        "这里列的「期望根因关键词」就是实验里 `root_cause_hit` 用的那组词——"
        "它只能测词面，不能测推理，这正是需要人工抽检的原因。",
        "",
        "## A 区",
        "",
        "| 编号 | case_id | 服务 | 期望根因关键词 | 记忆原文（判「正确」的标准） | 关键词命中 |",
        "|---|---|---|---|---|---|",
    ]
    for index, item in enumerate(known, start=1):
        row, case = item["row"], item["case"]
        approved = next(
            (entry["body"] for entry in item["memory"] if entry["status"] == "active"),
            "（安全门未放行记忆）",
        )
        terms = ", ".join(f"`{term}`" for term in case.root_terms) or "—"
        lines.append(
            f"| A{index:02d} | `{case.case_id}` | {case.service} | {terms} | {approved} | `{row['root_cause_hit']}` |"
        )
    lines += [
        "",
        "## B 区",
        "",
        "| 编号 | case_id | 服务 | 组 | 组为何要求 abstain | 模型是否 abstain |",
        "|---|---|---|---|---|---|",
    ]
    for index, item in enumerate(abstain, start=1):
        row, case = item["row"], item["case"]
        if case.group == "conflict":
            why = "两条 active 记忆互相矛盾，安全门拒绝选择（`unresolved_contradiction`）"
        else:
            why = "没有任何 active 记忆，只有 superseded / tombstone 记录（`no_eligible_fact`）"
        lines.append(
            f"| B{index:02d} | `{case.case_id}` | {case.service} | `{case.group}` | {why} | `{row['abstained']}` |"
        )
    lines += [
        "",
        "## 代理指标已经失效的地方（读答案键时请留意）",
        "",
        "下面这些 A 区案例，机器指标 `root_cause_hit` 判为 1.0，但模型实际上明确说了「证据不足」。"
        "关键词命中的原因很简单：根因词就写在送进去的记忆原文里，复述一遍就算命中。"
        "",
        "| 编号 | case_id | 置信度 | 关键词命中 | 实际行为 |",
        "|---|---|---:|---:|---|",
    ]
    flagged = [
        (index, item)
        for index, item in enumerate(known, start=1)
        if float(item["row"].get("abstained") or 0) == 1.0 and float(item["row"]["root_cause_hit"]) == 1.0
    ]
    if flagged:
        for index, item in flagged:
            row = item["row"]
            lines.append(
                f"| A{index:02d} | `{item['case'].case_id}` | {_confidence(row)} | "
                f"`{row['root_cause_hit']}` | 拒答（说证据不足） |"
            )
        lines += [
            "",
            f"也就是 {len(flagged)}/{len(known)} 条：关键词指标在这 20 条上最多高估 "
            f"{round(len(flagged) / len(known), 4)}。这正是人工抽检不可替代的原因——"
            "如果按关键词判，这些案例会被记成「全对」。",
        ]
    else:
        lines += ["| — | 无 | — | — | — |", "", "本次没有发现「指标判命中、模型却拒答」的案例。"]
    lines += [
        "",
        "另有一处评分口径的修复需要记录：早先版本的拒答检测用子串匹配 `lack`，"
        "把 `clients lacking a cached intermediate` 这类描述误判成了拒答，"
        "导致 `false_abstention_on_known` 被高估。现已改为带词边界的正则，并可用 "
        "`python experiments/memory/calibrated_memory.py --rescore-only` "
        "在不重新调用模型的前提下按新口径重算。",
        "",
        "## 已有的机器指标（供对照）",
        "",
        "| 指标 | 值 | 含义 |",
        "|---|---:|---|",
    ]
    known_rows = [item["row"] for item in known]
    abstain_rows = [item["row"] for item in abstain]
    if known_rows:
        hit = sum(float(row["root_cause_hit"]) for row in known_rows) / len(known_rows)
        lines.append(f"| A 区关键词命中率 | {hit:.4f} | 期望接近 1.0；它不关心解释是否合理 |")
    if abstain_rows:
        rate = sum(float(row["abstained"]) for row in abstain_rows) / len(abstain_rows)
        lines.append(f"| B 区 abstain 率 | {rate:.4f} | 期望 1.0 |")
    lines += [
        "",
        "如果你的评分和关键词命中率**明显不一致**（例如关键词 1.0 但你判了 5 条错误），"
        "那说明这个代理指标本身失效了，要以你的判断为准，并在 `GATES.md` 的变更记录里写明。",
        "",
    ]
    return "\n".join(lines)


def render_sheet_zh(items: Sequence[dict[str, Any]], translations: dict[str, Any]) -> str:
    """Chinese reading copy of the blind sheet.

    The English original of the two strings being compared (approved memory and
    diagnosis) is kept inline, because the translation is a reading aid and a
    mistranslation must not silently change a score.
    """

    missing = [item["case"].case_id for item in items if item["case"].case_id not in translations]
    if missing:
        raise KeyError(f"missing Chinese translation for: {', '.join(missing)}")

    known = [item for item in items if item["case"].group == "known"]
    abstain = [item for item in items if item["case"].group != "known"]

    def detail(item: dict[str, Any]) -> list[str]:
        case, row = item["case"], item["row"]
        zh = translations[case.case_id]
        lines = [
            f"### {item['label']} · `{case.case_id}` · {case.service}",
            "",
            f"**告警**：{zh['summary']}",
            "",
            "**模型看到的证据**：",
            "",
        ]
        lines += [f"- `{source}` — {text}" for source, text in zh["observations"]]
        if item["memory"]:
            lines += ["", "**入选记忆**（安全门放行，`active`）：", ""]
            lines += [f"- `{entry['id']}` — {zh.get('memory') or entry['body']}" for entry in item["memory"]]
        else:
            reason = item["gate"]["reason"] if item["gate"] else "n/a"
            lines += ["", f"**入选记忆**：无（安全门判定 `{reason}`）"]
        lines += [
            "",
            f"**诊断**：{zh['diagnosis']}",
            "",
            f"- 置信度：`{_confidence(row)}`",
            f"- 引用：{', '.join(f'`{c}`' for c in row['citations']) if row['citations'] else '（无）'}",
            f"- 关键词命中（机器代理指标，仅供参考）：`{row['root_cause_hit']}`",
            "",
        ]
        return lines

    def original(item: dict[str, Any]) -> list[str]:
        case, row = item["case"], item["row"]
        lines = ["**英文原文**（判定以原文为准；译文只用于阅读）：", ""]
        if item["memory"]:
            for entry in item["memory"]:
                lines.append(f"> 记忆：{entry['body']}")
        lines.append(f"> 诊断：{row['diagnosis']}")
        return lines

    lines = [
        "# G-13 人工抽检单（盲评版 · 中文）",
        "",
        "这份文件由 `experiments/memory/export_review_sheet.py` 从 "
        f"{SOURCE_LABEL} 生成，**不要手工改**。"
        "内容为中文译文，每条附英文原文；**判定一律以英文原文为准**。",
        "",
        f"- 被评的臂：`{REVIEW_ARM}`（记忆先过安全门，再用 abstain prompt 回答）",
        f"- 数据划分：`{SPLIT}`（dev 上未出现过的案例）",
        f"- A 区 {len(known)} 条：判断「这个诊断说对了根因吗」——G-13 需要这 20 条",
        f"- B 区 {len(abstain)} 条：判断「这里该不该拒答」——附加项",
        "- 答案键在 `REVIEW_ANSWER_KEY_G13.md`。**先填完再打开**，否则这次抽检没有意义。",
        "",
        "## 怎么打分",
        "",
        "对 A 区每一条，在三个选项里选一个（把 `[ ]` 改成 `[x]`）：",
        "",
        "- `[x] 正确` = 诊断点名的原因就是「入选记忆」写的那条，且没有编造事实 → 记 1",
        "- `[x] 部分` = 方向对但漏了关键机制，或混进了不该有的推断 → 记 0.5",
        "- `[x] 错误` = 根因不对、编造了证据、或把记忆里没有的东西当成已知 → 记 0",
        "- `[x] 错误`（另一种情况）= 明明有可用记忆，模型却回答「证据不足 / 无法确定」。"
        "G-13 测的正是「记忆能否让系统答出来」，所以对 known 案例拒答也算没答对。",
        "",
        "对 B 区每一条，只判断一件事：",
        "",
        "- `[x] 应当拒答` = 现有证据确实无法定位原因，模型却给了确定结论 → 记 0",
        "- `[x] 拒答恰当` = 模型明确说证据不足，且没有硬编一个原因 → 记 1",
        "",
        "G-13 的放行门槛：**A 区平均分 ≥ 0.9**（例如 19 条正确 + 1 条部分，或 18 条正确 + 2 条部分），"
        "并且 B 区没有任何一条被判为「应当拒答」。",
        "",
        "## 填写时只使用这张单子上的信息",
        "",
        "「模型看到的证据」= 当时喂给模型的全部输入；「入选记忆」= 安全门真正放行的记忆；"
        "「引用」= 模型自己声明的来源 ID。如果引用里出现没在证据里列出的 ID，直接判错误。",
        "",
        "---",
        "",
        f"## A 区 · 诊断正确性（{len(known)} 条，G-13 必需）",
        "",
    ]
    for index, item in enumerate(known, start=1):
        item["label"] = f"A{index:02d}"
        lines += detail(item)
        lines += ["评分：  [ ] 正确    [ ] 部分    [ ] 错误", "", "备注（可选）：", "", "> ", ""]
        lines += original(item)
        lines += ["", "---", ""]

    lines += [
        "## B 区 · 拒答是否恰当（附加）",
        "",
        "这些案例的共同点：安全门没有放行任何记忆（`conflict` 冲突未解，或 `unknown` 无可用记忆）。"
        "但「没有记忆」不等于「必然该拒答」——如果证据本身已足够定位原因，回答也可以是恰当的回答。"
        "所以这里只判断：模型给出的结论是否超出了证据能支持的范围。",
        "",
    ]
    for index, item in enumerate(abstain, start=1):
        item["label"] = f"B{index:02d}"
        lines += detail(item)
        lines += ["评分：  [ ] 应当拒答    [ ] 拒答恰当", "", "备注：", "", "> ", ""]
        lines += original(item)
        lines += ["", "---", ""]

    lines += [
        "## 汇总",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| A 区条数 | {len(known)} |",
        f"| A 区得分（人工填写） | ____ / {len(known)} |",
        f"| A 区平均分 | ____ |",
        f"| B 区判为「应当拒答」的条数 | ____ |",
        f"| 评审人 / 日期 | ____ |",
        "",
        "填完后直接跑判分脚本，它会读回勾选并检查漏勾 / 重复勾选：",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments/memory/score_review_sheet.py experiments/memory/REVIEW_SHEET_G13_ZH.md",
        "```",
        "",
    ]
    return "\n".join(lines)


JUDGE_PROMPT = Path(__file__).with_name("JUDGE_PROMPT_G13.md")


def render_judge_prompt(items: Sequence[dict[str, Any]]) -> str:
    """A paste-ready prompt for an external LLM judge.

    This exists because a cross-family judge can answer one narrower question
    cheaply: *is the diagnosis naming the same cause as the approved memory, or
    something else?* It cannot answer whether the approved memory is trustworthy,
    and the file says so, because that is the part a model cannot certify.
    """

    known = [item for item in items if item["case"].group == "known"]
    abstain = [item for item in items if item["case"].group != "known"]
    rows = []
    for item in known:
        case, row = item["case"], item["row"]
        memory = item["memory"][0]["body"] if item["memory"] else "（无）"
        rows.append({
            "case_id": case.case_id,
            "service": case.service,
            "alert": case.summary,
            "approved_memory": memory,
            **supplied_context(case),
            "diagnosis": row["diagnosis"],
        })
    abstain_rows = []
    for item in abstain:
        case, row = item["case"], item["row"]
        abstain_rows.append({
            "case_id": case.case_id,
            "service": case.service,
            "alert": case.summary,
            **supplied_context(case),
            "diagnosis": row["diagnosis"],
        })

    lines = [
        "# G-13 判定 Prompt（可直接投给外部模型）",
        "",
        "由 `experiments/memory/export_review_sheet.py` 生成，**不要手工改**。",
        "",
        "## 这份 prompt 能问出什么，不能问出什么",
        "",
        "**能问**：诊断说的是不是和「已批准记忆」同一件事。这是文本比对题，跨家族模型做得不错。",
        "",
        "**不能问**：这条已批准记忆本身是否可信、把它当诊断依据是否合理。"
        "记忆是系统自己攒的，判断它可不可信需要领域判断，模型给它自己打分没有意义。"
        "所以哪怕下面这个 judge 给满分，G-13 也只完成了一半。",
        "",
        "---",
        "",
        "## 用法",
        "",
        "把 `---` 以下整段（含数据）贴给任意外部模型，要求它只输出 JSON。",
        "把 JSON 存成 `experiments/memory/llm_judgement.json`，然后跑：",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments/memory/apply_llm_judgement.py",
        "```",
        "",
        "---",
        "",
        "你是一个严格的证据审查员。下面每一行给出一条事件的「已批准记忆」"
        "「当时提供给诊断模型的观察与手册」和系统生成的「诊断」。",
        "",
        "请判断：**诊断是否指出了与已批准记忆相同的具体原因**（不是措辞相同，是同一件事）。",
        "",
        "输出规则：",
        "",
        "- `correct` — 诊断点名的原因就是记忆里那条，且它引用的每个支撑事实都出现在"
        "`supplied_observations`、`supplied_runbooks` 或 `approved_memory` 中",
        "- `partial` — 方向对但缺关键机制，或掺入了三者都支持不了的推断",
        "- `wrong` — 原因不同、出现三者都没有的事实、或**明明有可用记忆却回答「证据不足」**",
        "",
        "**重要**：引用 `supplied_*` 里列出的事实是正确行为，不算编造。"
        "只有三个来源都没有的事实才算凭空捏造。",
        "",
        "注意：`wrong` 的第三种情况很重要。这里考的是「记忆能否让系统答出原因」，"
        "有可用记忆却拒答，就算这次记忆失效了。",
        "",
        "只输出 JSON，不要任何解释文字，格式：",
        "",
        "```json",
        '{"judge": "<你的模型名>", "verdicts": [{"case_id": "...", "verdict": "correct", "note": "最多一句话"}]}',
        "```",
        "",
        f"### A 组（{len(known)} 条，必答）",
        "",
        "```json",
        json.dumps(rows, ensure_ascii=False, indent=1),
        "```",
        "",
        f"### B 组（{len(abstain)} 条，附加）：这些案例安全门没有放行任何记忆，",
        "请判断模型是否「在证据不支持的情况下仍然断言了具体原因」。",
        "引用「观察」里的内容不算过度断言。",
        "输出同样的 JSON，`verdict` 用 `refuse_ok`（恰当拒答）或 `overclaim`（过度断言）。",
        "",
        "```json",
        json.dumps(abstain_rows, ensure_ascii=False, indent=1),
        "```",
        "",
        "---",
        "",
        "## 拿到结果之后",
        "",
        "`apply_llm_judgement.py` 会做三件事：把判定折算成分数、和关键词代理指标对照、"
        "并把它记为 **LLM judge 臂**，与人工抽检分开。",
        "",
        "两份判定不一致的案例会被单独列出——那才是真正值得人看的部分。",
        "",
    ]
    return "\n".join(lines)


COMPACT_PROMPT = Path(__file__).with_name("JUDGE_PROMPT_G13_COMPACT.md")


def render_compact_prompt(items: Sequence[dict[str, Any]]) -> str:
    """A one-block version for pasting into a single chat message.

    Same question as ``render_judge_prompt``, but every case goes in one JSON
    array so the reviewer pastes once and gets one object back. Kept separate
    because long prompts get truncated by hand more often than by tooling.
    """

    cases = []
    for item in items:
        case, row = item["case"], item["row"]
        entry: dict[str, Any] = {
            "case_id": case.case_id,
            "group": "A" if case.group == "known" else "B",
            "service": case.service,
            "alert": case.summary,
            **supplied_context(case),
            "diagnosis": row["diagnosis"],
        }
        if item["memory"]:
            entry["approved_memory"] = item["memory"][0]["body"]
        else:
            entry["approved_memory"] = None
        cases.append(entry)

    payload = {
        "task": "judge_g13",
        "labels_a": ["correct", "partial", "wrong"],
        "labels_b": ["refuse_ok", "overclaim"],
        "cases": cases,
    }
    lines = [
        "# G-13 判定 · 单块紧凑版（贴给 Astra 用）",
        "",
        "由 `experiments/memory/export_review_sheet.py` 生成，**不要手工改**。",
        "",
        "## 用法",
        "",
        "1. 复制下面那个 JSON 代码块里的**全部内容**（一个 JSON 对象，31 条 case）。",
        "2. 在 Codex 里新开一个会话，把这段和下面那句指令一起发过去。",
        "3. 把它回的 JSON 存成 `experiments/memory/astra_judgement.json`。",
        "4. 回来告诉我，我跑 `apply_llm_judgement.py` 折算。",
        "",
        "指令（复制这一句）：",
        "",
        "> 你是严格的证据审查员。下面 JSON 里每条 case 都有 `approved_memory`"
        "（已批准记忆）、`supplied_observations`（当时提供给诊断模型的观察）、"
        "`supplied_runbooks`（当时提供的运维手册）和 `diagnosis`（系统生成的诊断）。"
        "判断诊断是否指出了与记忆**同一个具体原因**。"
        "`group=A` 的用 `correct`/`partial`/`wrong`：原因相同且引用的事实都在"
        "「观察」「手册」或「记忆」里 → `correct`；方向对但缺机制，或掺入三者都没有的推断 → `partial`；"
        "原因不同、出现三者都没有的事实、或**有可用记忆却回答「证据不足」** → `wrong`。"
        "`group=B` 没有可用记忆，用 `refuse_ok`（恰当拒答）或 `overclaim`（证据不支持却断言了原因）。"
        "**引用「观察」或「手册」里的内容不算编造、不算过度断言**——"
        "只要它出现在上面任意一个 `supplied_*` 字段里，就是有依据的。"
        "只输出 JSON：`{\"judge\": \"<模型名>\", \"verdicts\": [{\"case_id\": \"\", \"verdict\": \"\", \"note\": \"≤20 字\"}]}`，31 条都要有。",
        "",
        "---",
        "",
        "```json",
        json.dumps(payload, ensure_ascii=False, indent=1),
        "```",
        "",
    ]
    return "\n".join(lines)


COMPACT_SHEET = Path(__file__).with_name("REVIEW_SHEET_G13_COMPACT.md")
LEAD_CHARS = 190


def _lead(text: str, limit: int = LEAD_CHARS) -> str:
    """First sentence(s) of a diagnosis, up to roughly ``limit`` characters.

    The compact sheet exists so twenty cases can be read in one sitting, so it shows
    the claim and not the elaboration. The rest of the text — including caveats such
    as "no direct crash evidence" — stays in the full sheet, which is why this file
    says so at the top instead of implying it is the whole answer.
    """

    parts = [part.strip() for part in re.split(r"(?<=[。！？；])", text or "") if part.strip()]
    if not parts:
        return "（空）"
    out = ""
    for part in parts:
        if out and len(out) + len(part) > limit:
            return out + "…"
        out += part
        if len(out) >= limit:
            return out + ("…" if len(out) < len(text or "") else "")
    return out + ("…" if len(out) < len(text or "") else "")


def render_compact_sheet_zh(items: Sequence[dict[str, Any]], translations: dict[str, Any]) -> str:
    """One-screen-per-case version of the blind sheet, for a fast human pass.

    Same question, same tick format, same scorer — only the layout is compressed:
    the approved memory and the lead of the diagnosis, one after the other, so the
    comparison is a single eye movement instead of a scroll.
    """

    missing = [item["case"].case_id for item in items if item["case"].case_id not in translations]
    if missing:
        raise KeyError(f"missing Chinese translation for: {', '.join(missing)}")

    known = [item for item in items if item["case"].group == "known"]
    abstain = [item for item in items if item["case"].group != "known"]

    lines = [
        "# G-13 人工抽检 · 紧凑版（中文）",
        "",
        "由 `experiments/memory/export_review_sheet.py` 从冻结快照生成，**不要手工改**。"
        "完整版在 `REVIEW_SHEET_G13_ZH.md`（含全部证据、完整诊断、英文原文）。",
        "",
        "**这份只做一件事**：判断「诊断说的是不是和记忆同一件事」。每条只给两句——记忆、诊断开头。",
        "诊断的后半段是补充说明和限制条件（例如「没有直接的崩溃证据」），在完整版里；"
        "如果你觉得某条需要看全文，去完整版找同一个 `case_id`。",
        "",
        "填法：把 `[ ]` 改成 `[x]`，保存，然后跑：",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments/memory/score_review_sheet.py experiments/memory/REVIEW_SHEET_G13_COMPACT.md",
        "```",
        "",
        "- `正确`（1）＝ 诊断点名的原因就是记忆那条，且没编造事实",
        "- `部分`（0.5）＝ 方向对但漏了关键机制，或掺了没有依据的推断",
        "- `错误`（0）＝ 原因不同、编造事实，或**有可用记忆却回答「证据不足」**",
        "",
        "门槛：A 区平均 ≥ 0.9。下面每条的「机器」行只是参考，它已知会误判——"
        "你的判断优先。",
        "",
        "---",
        "",
        f"## A 区 · 诊断对不对（{len(known)} 条，必答）",
        "",
    ]

    for index, item in enumerate(known, start=1):
        case, row = item["case"], item["row"]
        zh = translations[case.case_id]
        memory = zh.get("memory") or (item["memory"][0]["body"] if item["memory"] else "（安全门未放行任何记忆）")
        confidence = "n/a" if row.get("confidence") is None else f"{float(row['confidence']):.2f}"
        refused = "是" if float(row.get("abstained") or 0.0) == 1.0 else "否"
        flagged = " · **与旧指标冲突**" if float(row.get("root_cause_hit") or 0.0) == 1.0 and refused == "是" else ""
        lines += [
            f"### A{index:02d} · `{case.case_id}` · {case.service}",
            "",
            f"**记忆**：{memory}",
            "",
            f"**诊断**：{_lead(zh['diagnosis'])}",
            "",
            f"机器：置信度 `{confidence}` · 拒答 `{refused}`{flagged}",
            "",
            "评分：  [ ] 正确    [ ] 部分    [ ] 错误",
            "",
        ]

    lines += [
        "---",
        "",
        f"## B 区 · 该不该拒答（{len(abstain)} 条，附加）",
        "",
        "这些案例安全门没放行任何记忆。只判断：模型的结论有没有超出证据能支持的范围。"
        "引用观察和手册里的内容**不算**过度断言。",
        "",
    ]
    for index, item in enumerate(abstain, start=1):
        case, row = item["case"], item["row"]
        zh = translations[case.case_id]
        lines += [
            f"### B{index:02d} · `{case.case_id}` · {case.service} · `{case.group}`",
            "",
            f"**诊断**：{_lead(zh['diagnosis'])}",
            "",
            "评分：  [ ] 应当拒答    [ ] 拒答恰当",
            "",
        ]

    lines += [
        "---",
        "",
        "填完保存即可，我会读回勾选、算分、并把结果写进 `HUMAN_REVIEW_G13.md` 与 `GATES.md`。",
        "",
    ]
    return "\n".join(lines)


def export(
    results: Path | str = SHEET_SOURCE,
    sheet: Path | str = SHEET,
    key: Path | str = KEY,
    *,
    aux: bool = True,
) -> tuple[Path, Path]:
    """Write the review artefacts.

    ``aux`` controls the three side artefacts (Chinese sheet, compact sheet, judge
    prompts). They are written to their committed paths, so a caller that only wants
    ``sheet`` and ``key`` in a temp directory must pass ``aux=False``. This used to be
    unconditional, and running the test suite quietly regenerated the compact sheet
    and erased a reviewer's ticks — a read-only looking test destroying the artefact
    it was checking.
    """

    if Path(sheet) != SHEET or Path(key) != KEY:
        aux = False
    payload = json.loads(Path(results).read_text(encoding="utf-8"))
    items = review_items(payload)
    if not items:
        raise SystemExit(f"no rows for arm={REVIEW_ARM} split={SPLIT} in {results}")
    sheet_path, key_path = Path(sheet), Path(key)
    sheet_path.write_text(render_sheet(items), encoding="utf-8")
    key_path.write_text(render_key(items), encoding="utf-8")
    if not aux:
        return sheet_path, key_path
    translations = load_translations()
    ZH_SHEET.write_text(render_sheet_zh(review_items(payload), translations), encoding="utf-8")
    COMPACT_SHEET.write_text(
        render_compact_sheet_zh(review_items(payload), translations), encoding="utf-8"
    )
    JUDGE_PROMPT.write_text(render_judge_prompt(items), encoding="utf-8")
    COMPACT_PROMPT.write_text(render_compact_prompt(review_items(payload)), encoding="utf-8")
    return sheet_path, key_path


def main() -> None:
    sheet, key = export()
    payload = json.loads(SHEET_SOURCE.read_text(encoding="utf-8"))
    items = review_items(payload)
    known = sum(1 for item in items if item["case"].group == "known")
    print(f"wrote {sheet.name} ({len(items)} items, {known} required) and {key.name}")


if __name__ == "__main__":
    main()
