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


def evaluate_llm(provider: Callable[[str], tuple[dict[str, Any], float]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for case in CASES:
        try:
            body, latency = provider(prompt_for(case))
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
        "## 这组能关什么、不能关什么",
        "",
        "- **能关**：规则 A 是否把整个类别软化。补回后仍能在机制层面分开「换个词」与「换件事」。",
        f"- **不能关**：G-23 的延迟与成本条件。这组只有 {len(CASES)} 条，成本可忽略，"
        "但样本太小，不能当生产延迟证据。",
        "- **不能关**：它不是从 200 条冻结留出集里抽的，所以**不能**用来重算那个留出集的准确率。"
        "它是一组独立的对抗检查，不进 G-22 的分母。",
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
            def provider(prompt: str) -> tuple[dict[str, Any], float]:
                return call_verifier(client, base_url, model, key, prompt)

            rows["llm"] = evaluate_llm(provider)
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
