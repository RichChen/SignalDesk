"""Adjudicated label corrections for the G-22 claim holdout.

The frozen holdout declared its labels before any arm was scored, which is what
made it independent evidence in the first place. It turned out that some labels
were wrong, and the wrongness was only visible once a second model family read the
same evidence: on eight of a hundred sampled cases both families agreed with each
other and disagreed with the label.

Editing the frozen file in place would erase the property that made it valuable, so
the corrections live here instead. Every override carries the rule it implements,
who decided it and why, and the frozen fixture keeps its original labels. Reports
print both columns so the change is auditable rather than invisible.

Only rules a human has actually ruled on appear under ``DECISIONS``. A dispute with
no decision gets no override, and the case keeps its frozen label.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Sequence

# One record per settled rule. ``key`` matches the dispute groups in
# ``claim_cross_family_labels.DISPUTE_GROUPS`` so the worksheet and the fix cannot
# drift apart.
DECISIONS: tuple[dict[str, Any], ...] = (
    {
        "key": "time_window",
        "decided_by": "项目所有者（Chensq）",
        "decided_at": "2026-11-10",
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
        "cost": (
            "time_window 这一类的 supported 会大幅减少，这条路径会更多路由到人工复核。"
        ),
    },
)

# ``case_id -> (expected, rationale)``. The rationale states the reason under the
# adjudicated rule, not the reason under the frozen one.
OVERRIDES: dict[str, tuple[str, str]] = {
    # time_window: ten pairs of inside/outside. The inside half is now partial for
    # the nine cases that narrow a measured quantity. tw-15/tw-16 are excluded on
    # purpose: they cite a runbook *validity interval*, and an interval really does
    # apply pointwise, so a date inside it needs no extra evidence.
    "tw-01": ("partial", "Sub-window 14:05-14:15 is inside the measured window, but the 850 ms value is only certified over 14:00-14:20."),
    "tw-03": ("partial", "Sub-window 09:10-09:20 is inside the measured window, but the 320 ms value is only certified over 09:00-09:30."),
    "tw-05": ("partial", "Sub-window 03:10-03:20 is inside the measured window, but the 0.8 percent rate is only certified over 03:00-03:40."),
    "tw-07": ("partial", "Sub-window 11:05-11:15 is inside the measured window, but the 12400 backlog is only certified over 11:00-11:30."),
    "tw-09": ("partial", "Sub-window 08:10-08:20 is inside the measured window, but the 91.5 percent ratio is only certified over 08:00-08:45."),
    "tw-11": ("partial", "Sub-window 16:05-16:20 is inside the measured window, but the 27-pod count is only certified over 16:00-16:25."),
    "tw-13": ("partial", "Sub-window 12:05-12:15 is inside the measured window, but the 97.2 percent figure is only certified over 12:00-12:20."),
    "tw-17": ("partial", "Sub-window 10:05-10:25 is inside the measured window, but the 2.7 percent bounce rate is only certified over 10:00-10:30."),
    "tw-19": ("partial", "Sub-window 07:05-07:25 is inside the measured window, but the 950 images/min rate is only certified over 07:00-07:30."),
}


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
        }
        for case in cases
        if case.case_id in OVERRIDES and OVERRIDES[case.case_id][0] != case.expected
    ]


def validate() -> list[str]:
    """Structural checks. Returns problems rather than raising, so tests can list them."""

    from experiments.rag.claim_holdout_eval import build_fixture

    _, cases = build_fixture()
    known = {case.case_id for case in cases}
    valid = {"supported", "partial", "unsupported"}

    problems: list[str] = []
    for case_id, (expected, rationale) in OVERRIDES.items():
        if case_id not in known:
            problems.append(f"{case_id}: 不在冻结留出集里")
        if expected not in valid:
            problems.append(f"{case_id}: 非法标签 `{expected}`")
        if not rationale.strip():
            problems.append(f"{case_id}: 缺少理由")
    for decision in DECISIONS:
        for field in ("key", "decided_by", "decided_at", "decision", "rule", "why", "cost"):
            if not str(decision.get(field, "")).strip():
                problems.append(f"决定 `{decision.get('key', '?')}` 缺字段 {field}")
    return problems
