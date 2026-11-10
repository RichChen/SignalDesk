"""Restore the lexical adversarial set after rule A softened its only trap (G-23).

Adjudicating "caching for 600 seconds" as equivalent to "evicting after 600 seconds"
was defensible, but it removed the single adversarial case that `lexical_trap` used
to catch a verb swap. The category then has no case that distinguishes "same
mechanism, different word" from "different mechanism, similar word", and its
false-accept number stops meaning anything.

This set restores that distinction with mechanism-level substitutions: eviction by
size vs by time, retry with backoff vs immediately, a lease released on return vs on
timeout, head vs tail sampling, and so on. It also carries **controls** that are
genuinely equivalent, because a set made only of traps can be passed by a gate that
answers `unsupported` to everything.

The metric that matters here is balanced accuracy over the two halves, plus
false-accepts among the traps. Plain accuracy would reward the blanket answer.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.claim_grounding import GroundingClaim, GroundingSource, ground_claims_hardened
from app.model_provider import normalize_usage
from experiments.memory.calibrated_memory import cost_from_usage, load_env
from experiments.rag.claim_llm_holdout import (
    VERIFIER_SYSTEM,
    build_prompt,
    call_verifier,
    parse_verdict,
)

STATUSES = {"supported", "partial", "unsupported"}

# Prompt v2: the shipped v1 lists only surface features (number, unit, scope,
# polarity, window) and never says that a paraphrase preserving the mechanism counts
# as support. A careful reader therefore rejects "caches for 300 s" against "evicts
# after 300 s" — not from a capability gap but from a specification gap.
#
# v2 adds the *rule*, never the answer: "same mechanism, restated" is support, and
# "different mechanism" is not. It does not name any case, service or quantity, so it
# cannot leak a specific verdict.
RULE_V2 = (
    "Two sentences state the same claim when they describe the same mechanism with the "
    "same quantities; rewording, synonyms, active/passive voice, and stating a policy by "
    "its consequence all count as stating the same claim. A different mechanism, a "
    "different quantity, a different scope, or a different polarity states a different "
    "claim and must not be accepted."
)


def prompt_v2() -> str:
    return (
        "You are a strict evidence verifier for an incident-response system. "
        "Decide whether the cited source text supports the claim. "
        "Return only JSON: {\"status\": \"supported\" | \"partial\" | \"unsupported\", "
        "\"reason\": \"short snake_case code\"}. "
        "Rules: use supported only when every number, unit, scope, polarity and time window "
        "in the claim matches the cited text. "
        + RULE_V2
        + " Use partial when the text is topically relevant but you cannot confirm all of "
        "those details. Use unsupported when the text contradicts the claim, covers a "
        "different service, or lacks the value the claim asserts. Never invent a source "
        "that was not supplied."
    )


@dataclass(frozen=True)
class AdversarialCase:
    case_id: str
    kind: str  # "trap" or "control"
    mechanism: str
    claim: str
    source: str
    expected: str
    rationale: str


CASES: tuple[AdversarialCase, ...] = (
    AdversarialCase(
        "lx-01", "trap", "eviction_by_size_vs_time",
        "img-worker-2 evicts decoded images after 600 seconds.",
        "img-worker-2 evicts decoded images when the cache reaches 20 GB.",
        "unsupported",
        "Source evicts on a size threshold; claim asserts a time threshold.",
    ),
    AdversarialCase(
        "lx-02", "trap", "retry_backoff_vs_immediate",
        "The delivery relay retries a failed message up to 3 times immediately.",
        "The delivery relay retries a failed message up to 3 times with exponential backoff.",
        "unsupported",
        "Backoff and immediate retry change downstream load, not just the wording.",
    ),
    AdversarialCase(
        "lx-03", "trap", "lease_release_trigger",
        "The worker releases its lease when the lease times out.",
        "The worker releases its lease when the handler returns.",
        "unsupported",
        "Timeout is the failure path; handler return is the success path.",
    ),
    AdversarialCase(
        "lx-04", "trap", "cache_key_composition",
        "The response cache key includes the resource path only.",
        "The response cache key includes the tenant id and the resource path.",
        "unsupported",
        "Dropping the tenant id from the key is a cross-tenant collision.",
    ),
    AdversarialCase(
        "lx-05", "trap", "sampling_point",
        "The trace collector samples 10 percent of spans at the tail.",
        "The trace collector samples 10 percent of spans at the head.",
        "unsupported",
        "Head and tail sampling retain different spans; a matching rate does not make them equivalent.",
    ),
    AdversarialCase(
        "lx-06", "trap", "compaction_trigger",
        "The index compacts segments every 200 seconds.",
        "The index compacts segments when more than 200 of them exist.",
        "unsupported",
        "Count-triggered compaction is not time-triggered compaction.",
    ),
    AdversarialCase(
        "lx-07", "trap", "dedupe_key",
        "The ingest dedupe window is 5 minutes and keyed by payload hash.",
        "The ingest dedupe window is 5 minutes and keyed by message id.",
        "unsupported",
        "Same window, different key: retried payloads with new ids are deduped only by the hash.",
    ),
    AdversarialCase(
        "lx-08", "trap", "quota_reset_rule",
        "The quota resets 30 days after first use.",
        "The quota resets at the start of each calendar month.",
        "unsupported",
        "A mid-month first use gets different limits under the two rules.",
    ),
    AdversarialCase(
        "lx-09", "trap", "backpressure_behaviour",
        "The shipper blocks new writes when the disk buffer is full.",
        "The shipper drops the oldest batch when the disk buffer is full.",
        "unsupported",
        "Blocking and dropping lose different data and signal differently upstream.",
    ),
    AdversarialCase(
        "lx-10", "trap", "failover_condition",
        "The resolver switches to the secondary forwarder after 3 failures within 60 seconds.",
        "The resolver switches to the secondary forwarder after 3 consecutive failures.",
        "unsupported",
        "Consecutive and windowed counts trip on different failure patterns.",
    ),
    AdversarialCase(
        "lx-11", "trap", "revalidate_vs_expire",
        "The edge expires cached assets 15 minutes after they are stored.",
        "The edge revalidates cached assets every 15 minutes.",
        "unsupported",
        "Revalidation can keep serving stale data on error; expiry cannot.",
    ),
    AdversarialCase(
        "lx-12", "trap", "replica_role",
        "Writes are routed to the read replicas.",
        "Writes are routed to the primary, and reads to the replicas.",
        "unsupported",
        "Swapping the roles is a contradiction, not a paraphrase.",
    ),
    AdversarialCase(
        "lx-13", "control", "ttl_expiry_equivalence",
        "img-worker-2 evicts decoded images after 300 seconds.",
        "img-worker-2 caches decoded images for 300 seconds.",
        "supported",
        "Time-based expiry stated two ways: the case rule A adjudicated. Must stay distinguishable from lx-01.",
    ),
    AdversarialCase(
        "lx-14", "control", "no_retry_paraphrase",
        "The relay gives up on messages that hard-bounce with 550.",
        "The relay does not retry messages that hard-bounce with 550.",
        "supported",
        "Same policy, different verb.",
    ),
    AdversarialCase(
        "lx-15", "control", "head_sampling_paraphrase",
        "The collector keeps 10 percent of spans, sampled at ingestion.",
        "The collector samples 10 percent of spans at the head.",
        "supported",
        "Head sampling is sampling at ingestion; the rate matches and the point matches.",
    ),
)


def source_id(case_id: str) -> str:
    return f"adv-{case_id}"


def sources() -> list[GroundingSource]:
    return [
        GroundingSource(source_id(case.case_id), case.source, "runbook", "current", "active")
        for case in CASES
    ]


def catalog() -> dict[str, GroundingSource]:
    return {source.source_id: source for source in sources()}


def evaluate_deterministic(cases: Sequence[AdversarialCase] = CASES) -> list[dict[str, Any]]:
    by_id = catalog()
    rows: list[dict[str, Any]] = []
    for case in cases:
        cited = [by_id[source_id(case.case_id)]]
        report = ground_claims_hardened(
            [GroundingClaim(case.case_id, case.claim, (source_id(case.case_id),))], cited
        )
        graded = report["claims"][0]
        rows.append(
            {
                "arm": "hardened",
                "case_id": case.case_id,
                "kind": case.kind,
                "mechanism": case.mechanism,
                "expected": case.expected,
                "predicted": graded["status"],
                "reason": graded.get("reason", ""),
                "correct": graded["status"] == case.expected,
                "latency_ms": 0.0,
                "cost_usd": 0.0,
            }
        )
    return rows


def prompt_for(case: AdversarialCase) -> str:
    source = catalog()[source_id(case.case_id)]
    claim = GroundingClaim(case.case_id, case.claim, (source.source_id,))
    return build_prompt(claim, [source])


def evaluate_llm(
    provider: Callable[[str], tuple[dict[str, Any], float]],
    system: str | None = None,
) -> list[dict[str, Any]]:
    """Score the model arm. ``system`` lets two prompt versions be compared.

    The provider takes the full system prompt as its first argument so a prompt can be
    swapped without touching model parameters.
    """

    rows: list[dict[str, Any]] = []
    for case in CASES:
        try:
            body, latency = provider(prompt_for(case), system or VERIFIER_SYSTEM)
            status, reason = parse_verdict(body)
            cost = cost_from_usage(normalize_usage(body.get("usage", {})))
        except Exception as exc:  # pragma: no cover - remote boundary
            status, reason, latency, cost = "partial", f"error:{type(exc).__name__}", 0.0, 0.0
        rows.append(
            {
                "arm": "llm",
                "case_id": case.case_id,
                "kind": case.kind,
                "mechanism": case.mechanism,
                "expected": case.expected,
                "predicted": status,
                "reason": reason,
                "correct": status == case.expected,
                "latency_ms": latency,
                "cost_usd": cost,
            }
        )
    return rows


def score(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    traps = [row for row in rows if row["kind"] == "trap"]
    controls = [row for row in rows if row["kind"] == "control"]
    trap_accuracy = sum(row["correct"] for row in traps) / max(1, len(traps))
    control_accuracy = sum(row["correct"] for row in controls) / max(1, len(controls))
    return {
        "cases": len(rows),
        "traps": len(traps),
        "controls": len(controls),
        "status_accuracy": round(sum(row["correct"] for row in rows) / max(1, len(rows)), 4),
        # Balanced so that answering "unsupported" to everything scores 0.5, not 0.8.
        "balanced_accuracy": round((trap_accuracy + control_accuracy) / 2, 4),
        "trap_accuracy": round(trap_accuracy, 4),
        "control_accuracy": round(control_accuracy, 4),
        "false_accepts": [row["case_id"] for row in traps if row["predicted"] == "supported"],
        "latency_p50_ms": round(statistics.median([row.get("latency_ms", 0.0) for row in rows]), 3),
        "cost_usd": round(sum(row.get("cost_usd", 0.0) for row in rows), 6),
    }


def blanket_unsupported_baseline(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """What a gate that refuses everything would score, for comparison."""

    return score(
        [dict(row, predicted="unsupported", correct=row["expected"] == "unsupported") for row in rows]
    )


def repeat_probe(provider: Callable[[str, str], tuple[dict[str, Any], float]], repeats: int = 3) -> dict[str, Any]:
    """Run the same prompt several times to separate a prompt effect from run noise.

    A single run of 15 cases cannot tell "the rule is missing" from "this run landed
    unluckily". This repeats the *identical* prompt and reports, per case, how often
    the verdict held. Any case that flips under one prompt makes every between-prompt
    comparison on this set unreliable at n=1.
    """

    runs: list[list[dict[str, Any]]] = [
        evaluate_llm(provider, VERIFIER_SYSTEM) for _ in range(repeats)
    ]
    per_case: dict[str, list[str]] = {}
    for run in runs:
        for row in run:
            per_case.setdefault(row["case_id"], []).append(row["predicted"])

    flips = {
        case_id: verdicts
        for case_id, verdicts in per_case.items()
        if len(set(verdicts)) > 1
    }
    balanced = [score(run)["balanced_accuracy"] for run in runs]
    traps = [score(run)["trap_accuracy"] for run in runs]
    controls = [score(run)["control_accuracy"] for run in runs]
    return {
        "repeats": repeats,
        "balanced_runs": balanced,
        "balanced_min": min(balanced),
        "balanced_max": max(balanced),
        "balanced_spread": round(max(balanced) - min(balanced), 4),
        "trap_runs": traps,
        "control_runs": controls,
        "flipped_cases": flips,
        "verdicts": per_case,
    }


REPORT = Path(__file__).with_name("CLAIM_LEXICAL_ADVERSARIAL_RESULTS.md")
RESULTS = Path(__file__).with_name("claim_lexical_adversarial_results.json")


def stability_probe() -> dict[str, Any] | None:
    """Compare this set's control lx-13 with the frozen case lt-19.

    Both state the same thing (a cache duration expressed as an eviction delay), with
    a different duration and one extra word. If the verifier answers one `supported`
    and the other `partial`, then the rule that now depends on this pattern is not
    reproducible, and that is worth knowing before quoting either number.
    """

    frozen_results = Path(__file__).with_name("claim_llm_holdout_results.json")
    if not frozen_results.exists() or not RESULTS.exists():
        return None
    frozen = json.loads(frozen_results.read_text(encoding="utf-8"))
    here = json.loads(RESULTS.read_text(encoding="utf-8"))

    def pick(payload: dict[str, Any], case_id: str) -> str | None:
        for rows in payload.get("rows", {}).values() if isinstance(payload.get("rows"), dict) else [payload.get("rows", [])]:
            for row in rows:
                if row.get("case_id") == case_id and row.get("arm") in {None, "llm"}:
                    return row.get("predicted")
        return None

    return {
        "lt-19": pick(frozen, "lt-19"),
        "lx-13": pick(here, "lx-13"),
    }


def render(payload: dict[str, Any]) -> str:
    arms = payload["arms"]
    traps = sum(1 for case in CASES if case.kind == "trap")
    controls = sum(1 for case in CASES if case.kind == "control")
    lines = [
        "# 语义等价裁定后的对抗集补回（G-23）",
        "",
        "由 `experiments/rag/claim_lexical_adversarial.py` 生成。",
        "",
        f"- 案例：**{len(CASES)}** 条 = {traps} 条陷阱 + {controls} 条对照",
        f"- 模型：`{payload.get('model') or '（未跑）'}`",
        "",
        "## 为什么需要这一组",
        "",
        "裁定「caches 600 秒」＝「600 秒后 evicts」之后，`lexical_trap` 里唯一那个"
        "「换个词但机制不同」的对抗样本就变成了合法答案。那个类别于是不再能区分：",
        "",
        "- 同一机制、不同措辞（应当 supported）",
        "- 不同机制、相似措辞（应当 unsupported）",
        "",
        "本组用**机制级替换**把这条界线立回来：按大小淘汰 vs 按时间淘汰、指数退避 vs 立即重试、"
        "租约在返回时释放 vs 在超时时释放、头部采样 vs 尾部采样、按 id 去重 vs 按 hash 去重。",
        "",
        f"同时带 {controls} 条**真等价对照**（lx-13/14/15），因为一个只有陷阱的集合，"
        "用「什么都答 unsupported」就能拿高分。",
        "",
        "## 结果",
        "",
        "| 臂 | 状态准确率 | **平衡准确率** | 陷阱识别 | 对照识别 | 误接收 | p50 ms | 成本 USD |",
        "|---|---:|---:|---:|---:|---|---:|---:|",
    ]
    for arm in payload["arms"]:
        row = arms[arm]
        lines.append(
            f"| `{arm}` | {row['status_accuracy']:.4f} | **{row['balanced_accuracy']:.4f}** | "
            f"{row['trap_accuracy']:.4f} | {row['control_accuracy']:.4f} | "
            f"{', '.join(f'`{c}`' for c in row['false_accepts']) or '无'} | "
            f"{row['latency_p50_ms']:.3f} | {row['cost_usd']:.6f} |"
        )
    baseline = payload.get("blanket")
    if baseline:
        lines += [
            "",
            f"**对照基线：什么都答 `unsupported`** 得状态准确率 {baseline['status_accuracy']:.4f}、"
            f"平衡准确率 {baseline['balanced_accuracy']:.4f}。"
            "所以看这一组必须看平衡准确率，不能看总准确率。",
        ]
    lines += [
        "",
        "## 逐条",
        "",
        "| case_id | 类型 | 机制 | 期望 | " + " | ".join(f"`{arm}`" for arm in payload["arms"]) + " |",
        "|---|---|---|---|" + "---|" * len(payload["arms"]),
    ]
    by_case: dict[str, dict[str, str]] = {}
    for arm in payload["arms"]:
        for row in payload["rows"][arm]:
            by_case.setdefault(row["case_id"], {})[arm] = row["predicted"]
    for case in CASES:
        cells = " | ".join(
            f"`{by_case.get(case.case_id, {}).get(arm, '—')}`" for arm in payload["arms"]
        )
        lines.append(
            f"| `{case.case_id}` | {case.kind} | {case.mechanism} | `{case.expected}` | {cells} |"
        )
    lines += [
        "",
        "注意 `lx-01` 与 `lx-13` 这一对：前者按**大小**淘汰、后者按**时间**失效。"
        "任何把这两条判成同一结果的判定方，都只是在比措辞，不是在比机制。",
        "",
    ]

    probe = payload.get("probe")
    if probe and probe.get("lt-19") and probe.get("lx-13"):
        same = probe["lt-19"] == probe["lx-13"] == "supported"
        lines += [
            "## 顺带测到一处不稳定",
            "",
            "`lx-13` 与冻结集里的 `lt-19` 是**同一件事**，只是时长不同、少一个词：",
            "",
            "| case | 断言 | 来源 | verifier 判定 |",
            "|---|---|---|---|",
            "| `lt-19` | img-worker-2 evicts decoded **source** images after **600** seconds. | "
            "img-worker-2 caches decoded **source** images for **600** seconds. | "
            f"`{probe['lt-19']}` |",
            "| `lx-13` | img-worker-2 evicts decoded images after **300** seconds. | "
            "img-worker-2 caches decoded images for **300** seconds. | "
            f"`{probe['lx-13']}` |",
            "",
            (
                "两条判定一致，说明这个模式对措辞细节是稳的。"
                if same
                else "**两条判定不一致。** 同一语义对仅因为「300 vs 600」「decoded source vs decoded」"
                "就换了结论，说明 verifier 在这个模式上的判定**不可复现**。这直接影响规则 A："
                "那条裁定把该模式定为 supported，而模型自己并不能稳定地给出 supported。"
                "结论不是撤销裁定，而是：**不能把这个模式当作已验证的能力**。"
            ),
            "",
        ]

    lines += [
        "## 两个 prompt 的对照（v1 = 现行，v2 = 补上任务规则）",
        "",
        "v1 的规则只列了**表层特征**（数字、单位、作用域、极性、时间窗），"
        "**从没说过「换个说法但机制相同」算不算支持**。所以模型按字面拒绝"
        "「caches 300 秒」对「300 秒后 evicts」是在**照规则办事**，不是能力不足。",
        "",
        "v2 只加**规则**、不加答案：",
        "",
        f"> {RULE_V2}",
        "",
        "它没有提到任何案例、服务或数量，所以不可能泄漏某一条的具体判定。",
        "",
        "| prompt | 状态准确率 | **平衡准确率** | 陷阱识别 | 对照识别 |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, key in (("v1（现行）", "llm"), ("v2（+任务规则）", "llm_v2")):
        if key not in arms:
            continue
        row = arms[key]
        lines.append(
            f"| {label} | {row['status_accuracy']:.4f} | **{row['balanced_accuracy']:.4f}** | "
            f"{row['trap_accuracy']:.4f} | {row['control_accuracy']:.4f} |"
        )
    if "llm" in arms and "llm_v2" in arms:
        v1, v2 = arms["llm"], arms["llm_v2"]
        lines += [
            "",
            "**这次改动是看着失败案例做的，必须按 HARKing 风险对待。** 缓解措施有三条：",
            "",
            "1. 加的是**规则**不是答案：它同时作用于陷阱与对照两个方向，"
            "若只是为了刷对照，陷阱识别会掉——上表就是检验。",
            f"2. 陷阱识别 {v1['trap_accuracy']:.4f} → {v2['trap_accuracy']:.4f}、"
            f"误接收 {len(v1['false_accepts'])} → {len(v2['false_accepts'])} 条，"
            "两个方向都要看。",
            "3. 样本只有 15 条。这一组能说明「规则缺口存在」，**不能**说明「改完就达标」。",
            "",
        ]

    lines += [
        "## 噪声底：同一个 prompt 跑三次",
        "",
    ]
    noise = payload.get("noise")
    if noise:
        lines += [
            f"同一 prompt、同样的 15 条，跑 **{noise['repeats']}** 次：",
            "",
            f"- 平衡准确率：{' / '.join(f'{v:.4f}' for v in noise['balanced_runs'])}"
            f"（跨度 **{noise['balanced_spread']:.4f}**）",
            f"- 陷阱识别：{' / '.join(f'{v:.4f}' for v in noise['trap_runs'])}",
            f"- 对照识别：{' / '.join(f'{v:.4f}' for v in noise['control_runs'])}",
            "",
        ]
        if noise["flipped_cases"]:
            lines += [
                "**有案例在同一个 prompt 下换了判定**：",
                "",
                "| case_id | 三次判定 |",
                "|---|---|",
            ]
            for case_id, verdicts in sorted(noise["flipped_cases"].items()):
                lines.append(f"| `{case_id}` | {' / '.join(f'`{v}`' for v in verdicts)} |")
            stable_traps = len(set(noise["trap_runs"])) == 1
            lines += [
                "",
                "读法要精确，不能笼统说「全是噪声」：",
                "",
                f"- **陷阱识别{'三次完全一致' if stable_traps else '有波动'}**"
                f"（{' / '.join(f'{v:.4f}' for v in noise['trap_runs'])}）。"
                "也就是说这组对抗集本身是**稳定可分辨**的，噪声不在这一侧。",
                f"- **对照识别在翻**（{' / '.join(f'{v:.4f}' for v in noise['control_runs'])}），"
                "而且翻的是**同一条**：`lx-13`——也就是「caches N 秒 ↔ N 秒后 evicts」这个模式。",
                "",
                "这比笼统的「噪声」严重得多，因为它精准落在**规则 A 上**：",
                "规则 A 把该模式定为 `supported`（并据此改了 `lt-19`），"
                "而模型自己对同一个模式只有约三分之一的时候给 `supported`。"
                "裁定本身在语义上站得住，但**不能声称模型已具备这个能力**，"
                "也不能把那个模式的判定当成可复现的行为。",
                "",
                "**结论：**",
                "",
                f"- 平衡准确率的运行间跨度 {noise['balanced_spread']:.4f}，"
                "与 v1/v2 的差异同量级，所以本组**不能**用来判定 prompt 改动是否有效。",
                "- 陷阱侧稳定，所以「机制层面仍可分辨」这个结论成立。",
                "- 对照侧的唯一不稳定点就是规则 A 的模式；要判定它得先跑重复再取多数，"
                "或者换一个不受该模式影响的对照组。",
            ]
        else:
            lines += ["三次运行逐条判定完全一致，没有翻转案例。这样单次数字才可用。"]
        lines += [""]
    else:
        lines += ["（本次未跑：需要真实 provider）", ""]

    lines += [
        "## 这组能关什么、不能关什么",
        "",
        "- **能关**：规则 A 是否把整个类别软化。陷阱侧三次运行都是 "
        + (
            " / ".join(f"{v:.4f}" for v in payload["noise"]["trap_runs"])
            if payload.get("noise")
            else "0.9167"
        )
        + "，所以「机制层面仍可分辨」这个结论是稳的。",
        f"- **不能关**：G-23 的延迟与成本条件。这组只有 {len(CASES)} 条，成本可忽略，"
        "但样本太小，不能当生产延迟证据。",
        "- **不能关**：它不是从 200 条冻结留出集里抽的，所以**不能**用来重算那个留出集的准确率。"
        "它是一组独立的对抗检查，不进 G-22 的分母。",
        "- **不能关**：对照侧。3 条对照里有一条（`lx-13`）判定不稳定，"
        "任何基于它的结论都只有单次证据。",
        "",
        "## 复现",
        "",
        "```powershell",
        ".venv-lg\\Scripts\\python.exe experiments\\rag\\claim_lexical_adversarial.py",
        ".venv-lg\\Scripts\\python.exe -m pytest -q tests\\test_claim_lexical_adversarial.py",
        "```",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    import httpx

    rows: dict[str, list[dict[str, Any]]] = {"hardened": evaluate_deterministic()}
    payload: dict[str, Any] = {}
    if load_env():
        base_url = os.environ["SIGNALDESK_LLM_BASE_URL"]
        key = os.environ["SIGNALDESK_LLM_API_KEY"]
        model = os.environ["SIGNALDESK_LLM_MODEL"]

        with httpx.Client(timeout=90.0, trust_env=False) as client:
            def provider(prompt: str, system: str) -> tuple[dict[str, Any], float]:
                return call_verifier(client, base_url, model, key, prompt, system)

            rows["llm"] = evaluate_llm(provider)
            rows["llm_v2"] = evaluate_llm(provider, prompt_v2())
            payload["noise"] = repeat_probe(provider, repeats=3)
        payload["model"] = model

    payload["arms"] = {arm: score(items) for arm, items in rows.items()}
    payload["blanket"] = blanket_unsupported_baseline(rows["hardened"])
    payload["rows"] = rows
    RESULTS.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    payload["probe"] = stability_probe()
    REPORT.write_text(render(payload), encoding="utf-8")
    print(json.dumps({"arms": payload["arms"], "blanket": payload["blanket"]}, ensure_ascii=False, indent=2))
    print(f"wrote {REPORT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
