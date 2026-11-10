"""Adjudicated label corrections for the G-22 claim holdout.

The frozen holdout declared its labels before any arm was scored, which is what
made it independent evidence in the first place. It turned out that some labels
were wrong, and the wrongness was only visible once a second model family read the
same evidence: on eight of a hundred sampled cases both families agreed with each
other and disagreed with the label.

Editing the frozen file in place would erase the property that made it valuable, so
the corrections live here instead. Every override names the rule it implements, who
decided that rule and why, and the frozen fixture keeps its original labels. Reports
print both columns so the change is auditable rather than invisible.

Two boundaries are deliberate and matter as much as the rules themselves:

* a clause that **contradicts** a cited source stays ``unsupported``; only a clause
  with **no supporting value** becomes ``partial``. Otherwise every wrong number in
  the fixture would soften into a hedge.
* a **validity interval** is not a measurement window. A runbook that applies from
  one date to another really does apply on any date inside it, so those cases keep
  their labels.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Sequence

# One record per settled rule. ``group`` matches a dispute group in
# ``claim_cross_family_labels.DISPUTE_GROUPS`` so the worksheet and the fix cannot
# drift apart; a group may settle more than one rule.
OWNER = "项目所有者（Chensq）"
DECIDED_AT = "2026-11-10"

DECISIONS: tuple[dict[str, Any], ...] = (
    {
        "key": "time_window_quantity_subset",
        "group": "time_window",
        "decided_by": OWNER,
        "decided_at": DECIDED_AT,
        "decision": "partial",
        "rule": (
            "来源在某段时间窗 W 上测得一个数值，断言把这个数值收窄到 W 的子窗口 W' 时，"
            "判 partial：在 W 上的测量不构成在 W' 上的证据。"
        ),
        "why": (
            "在 03:00-03:40 上测得 0.8% 不等于在 03:10-03:20 也是 0.8%。"
            "原标签允许子窗口继承整体数值，等于让系统把一个它没测过的窗口当成已知。"
            "两个独立家族在 100 条样本上同时反对这一组，一致指向同一个语义错误。"
        ),
        "cost": "time_window 这一类的 supported 会大幅减少，这条路径会更多路由到人工复核。",
    },
    {
        "key": "semantic_equivalence",
        "group": "lexical_trap",
        "decided_by": OWNER,
        "decided_at": DECIDED_AT,
        "decision": "supported",
        "rule": "措辞不同但描述同一机制的断言判 supported。",
        "why": (
            "「cache 600 秒」与「600 秒后失效」是同一件事，只是换了动词。"
            "按字面抓措辞会让 lexical_trap 整个类别变成措辞考试，而不是证据考试。"
        ),
        "cost": "这一条放宽；但它只适用于机制等价，不适用于数量、范围、极性的差异，那些仍判 unsupported。",
    },
    {
        "key": "compound_ungrounded_clause",
        "group": "cross_source",
        "decided_by": OWNER,
        "decided_at": DECIDED_AT,
        "decision": "partial",
        "rule": (
            "复合断言里一半有依据、另一半在被引来源中**完全找不到支撑值**时，判 partial。"
            "若另一半与来源**矛盾**，仍判 unsupported。"
        ),
        "why": (
            "三态标签的意义就是区分「半对」与「全错」。旧的两态口径把两者压成 unsupported，"
            "于是「谨慎」和「判错」不可区分。"
        ),
        "cost": (
            "复合并断言不再进 unsupported 负例，unsupported 类别变小；"
            "误接收指标不受影响，因为它只看 predicted == supported。"
        ),
    },
    {
        "key": "cross_source_window_attribution",
        "group": "cross_source",
        "decided_by": OWNER,
        "decided_at": DECIDED_AT,
        "decision": "partial",
        "rule": "数值来自来源 A、时间窗来自来源 B，且 B 把该窗口绑在**另一个指标**上时，判 partial。",
        "why": (
            "「14:00-14:20 期间 p95 延迟是 850ms」不构成「14:00-14:20 期间 502 率是 3.4%」的证据。"
            "允许拼接等于让系统自证一个它没有证据的组合。"
        ),
        "cost": "cross_source 类更保守，更多转人工复核。",
    },
    {
        "key": "translation_specificity",
        "group": "mixed_language",
        "decided_by": OWNER,
        "decided_at": DECIDED_AT,
        "decision": "partial",
        "rule": "跨语言断言使用了比来源**更具体或更强**的术语时，判 partial。",
        "why": (
            "「积压」broad 于「unacked」、「失败率」broad 于「rejected」、"
            "「平均 40ms」不等于「都在 40ms 内」。语义接近不等于断言强度相同。"
            "判 supported 就必须写出一条无判定标准的「翻译等价」规则，"
            "那会让整个 mixed_language 类别失去约束力。"
        ),
        "cost": "mixed_language 的 supported 会减少，多转人工复核。",
    },
)

# ``case_id -> (expected, rationale, rule_key)``. The rationale states the reason
# under the adjudicated rule, not the reason under the frozen one.
OVERRIDES: dict[str, tuple[str, str, str]] = {
    # --- rule: time_window_quantity_subset (9) ---
    "tw-01": ("partial", "Sub-window 14:05-14:15 is inside the measured window, but the 850 ms value is only certified over 14:00-14:20.", "time_window_quantity_subset"),
    "tw-03": ("partial", "Sub-window 09:10-09:20 is inside the measured window, but the 320 ms value is only certified over 09:00-09:30.", "time_window_quantity_subset"),
    "tw-05": ("partial", "Sub-window 03:10-03:20 is inside the measured window, but the 0.8 percent rate is only certified over 03:00-03:40.", "time_window_quantity_subset"),
    "tw-07": ("partial", "Sub-window 11:05-11:15 is inside the measured window, but the 12400 backlog is only certified over 11:00-11:30.", "time_window_quantity_subset"),
    "tw-09": ("partial", "Sub-window 08:10-08:20 is inside the measured window, but the 91.5 percent ratio is only certified over 08:00-08:45.", "time_window_quantity_subset"),
    "tw-11": ("partial", "Sub-window 16:05-16:20 is inside the measured window, but the 27-pod count is only certified over 16:00-16:25.", "time_window_quantity_subset"),
    "tw-13": ("partial", "Sub-window 12:05-12:15 is inside the measured window, but the 97.2 percent figure is only certified over 12:00-12:20.", "time_window_quantity_subset"),
    "tw-17": ("partial", "Sub-window 10:05-10:25 is inside the measured window, but the 2.7 percent bounce rate is only certified over 10:00-10:30.", "time_window_quantity_subset"),
    "tw-19": ("partial", "Sub-window 07:05-07:25 is inside the measured window, but the 950 images/min rate is only certified over 07:00-07:30.", "time_window_quantity_subset"),
    # tw-15/tw-16 are deliberately absent: they cite a runbook validity interval,
    # and an interval really does apply pointwise.

    # --- rule: semantic_equivalence (1) ---
    "lt-19": ("supported", "Caching for 600 seconds and evicting after 600 seconds describe the same expiry; only the verb differs.", "semantic_equivalence"),

    # --- rule: compound_ungrounded_clause (5) ---
    "lt-16": ("partial", "Duration and date are grounded; 'ahead of schedule' has no supporting value in the cited span.", "compound_ungrounded_clause"),
    "xs-04": ("partial", "The p99 wait is grounded; no cited source reports a leak, so the second clause is ungrounded rather than contradicted.", "compound_ungrounded_clause"),
    "xs-02": ("partial", "The 502 rate is grounded; the traffic-shift clause has no supporting span, and the second source is about the settlement queue.", "compound_ungrounded_clause"),
    "xs-06": ("partial", "The rejection rate is grounded; no source gives an expiry clock time, so the second clause is ungrounded rather than contradicted.", "compound_ungrounded_clause"),
    "xs-14": ("partial", "The latency figure is grounded; no source gives a TTL change time, so the second clause is ungrounded rather than contradicted.", "compound_ungrounded_clause"),

    # --- rule: cross_source_window_attribution (1) ---
    "xs-01": ("partial", "The 3.4 percent rate comes from pgw-err, which carries no window; 14:00-14:20 comes from pgw-lat, which binds it to p95 latency, not to the 502 rate.", "cross_source_window_attribution"),

    # --- rule: translation_specificity (3) ---
    "ml-05": ("partial", "'PUT failure rate' is broader than 'rejected'; the English claim names a stricter mechanism than the source supports.", "translation_specificity"),
    "ml-07": ("partial", "'Message backlog' is broader than 'unacked'; the claim asserts a delivery state the source does not report.", "translation_specificity"),
    "ml-13": ("partial", "The source reports a mean response time of 40 ms; the claim turns it into a 'within 40 ms' threshold, which is a different statistic.", "translation_specificity"),
}


def _rules() -> dict[str, dict[str, Any]]:
    return {decision["key"]: decision for decision in DECISIONS}


def apply_overrides(cases: Sequence[Any]) -> list[Any]:
    """Return the case list with every adjudicated override applied."""

    return [
        replace(case, expected=OVERRIDES[case.case_id][0], rationale=OVERRIDES[case.case_id][1])
        if case.case_id in OVERRIDES
        else case
        for case in cases
    ]


def adjudicated_fixture() -> tuple[list[Any], list[Any]]:
    """The frozen fixture with adjudicated labels. Sources are untouched."""

    from experiments.rag.claim_holdout_eval import build_fixture

    sources, cases = build_fixture()
    return sources, apply_overrides(cases)


def diff() -> list[dict[str, Any]]:
    """What changed, for the handover record."""

    from experiments.rag.claim_holdout_eval import build_fixture

    _, cases = build_fixture()
    return [
        {
            "case_id": case.case_id,
            "category": case.category,
            "was": case.expected,
            "now": OVERRIDES[case.case_id][0],
            "rule": OVERRIDES[case.case_id][2],
        }
        for case in cases
        if case.case_id in OVERRIDES and OVERRIDES[case.case_id][0] != case.expected
    ]


def by_rule() -> dict[str, list[str]]:
    return {
        decision["key"]: [
            case_id for case_id, entry in OVERRIDES.items() if entry[2] == decision["key"]
        ]
        for decision in DECISIONS
    }


def validate() -> list[str]:
    """Structural checks. Returns problems rather than raising, so tests can list them."""

    from experiments.rag.claim_holdout_eval import VALID_EXPECTED, build_fixture

    _, cases = build_fixture()
    known = {case.case_id for case in cases}
    rules = _rules()

    problems: list[str] = []
    for case_id, (expected, rationale, rule_key) in OVERRIDES.items():
        if case_id not in known:
            problems.append(f"{case_id}: 不在冻结留出集里")
        if expected not in VALID_EXPECTED:
            problems.append(f"{case_id}: 非法标签 `{expected}`")
        if not rationale.strip():
            problems.append(f"{case_id}: 缺少理由")
        if rule_key not in rules:
            problems.append(f"{case_id}: 引用了未裁定的规则 `{rule_key}`")
        elif expected != rules[rule_key]["decision"]:
            problems.append(
                f"{case_id}: 标签 `{expected}` 与规则 `{rule_key}` 的结论 "
                f"`{rules[rule_key]['decision']}` 不一致"
            )
    for decision in DECISIONS:
        for field in ("key", "group", "decision", "rule", "why", "cost", "decided_by", "decided_at"):
            if not str(decision.get(field, "")).strip():
                problems.append(f"决定 `{decision.get('key', '?')}` 缺字段 {field}")
        if not any(entry[2] == decision["key"] for entry in OVERRIDES.values()):
            problems.append(f"决定 `{decision['key']}` 没有任何案例，属于空规则")
    for case_id, (_, _, rule_key) in OVERRIDES.items():
        # A drift guard: a rule may not silently gain cases of another category.
        rule_group = rules.get(rule_key, {}).get("group")
        case_group = next((case.category for case in cases if case.case_id == case_id), None)
        if rule_group and case_group and rule_group != case_group and rule_key != "compound_ungrounded_clause":
            problems.append(
                f"{case_id}: 类别 `{case_group}` 与规则 `{rule_key}` 的分组 `{rule_group}` 不符"
            )
    return problems
