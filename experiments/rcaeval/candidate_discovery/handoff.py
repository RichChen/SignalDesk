"""Render the label-free candidate discovery export as an offline handoff."""

import argparse
from html import escape
import json
from pathlib import Path
import re

from experiments.rcaeval.span_pair.handoff import table


STYLE = """
* { box-sizing: border-box; }
html { color-scheme: light; }
body { margin: 0; color: #182e36; background: #f2f6f5;
       font: 16px/1.65 system-ui, 'Microsoft YaHei', sans-serif; }
main { width: min(64rem, 100%); padding: clamp(1.1rem, 4vw, 3rem); margin: auto; }
h1, h2, h3 { line-height: 1.25; margin: 0; }
h1 { font-size: clamp(1.8rem, 5vw, 2.65rem); }
h2 { font-size: 1.35rem; }
h3 { font-size: 1rem; margin-top: 1.5rem; margin-bottom: .4rem; }
header p { max-width: 40rem; color: #43585f; }
nav { display: flex; flex-wrap: wrap; gap: .45rem 1rem; margin: 1.25rem 0; }
a { color: #135854; text-underline-offset: .2em; }
article { margin: 1rem 0 1.5rem; padding: clamp(1rem, 3vw, 1.75rem);
          border: 1px solid #b9ceca; border-radius: .75rem; background: white; }
article:target { outline: .18rem solid #34736b; }
code { overflow-wrap: anywhere; }
.verdict { margin: .85rem 0 1rem; border-left: .25rem solid #2c766d;
           padding: .7rem .9rem; background: #eaf5f2; }
.fallback { border-color: #a06a23; background: #fbf2e4; }
.verdict p { margin: .35rem 0 0; }
.data { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { border-bottom: 1px solid #d4e1de; text-align: left; padding: .5rem .55rem; }
th { background: #f2f6f5; }
td:first-child { overflow-wrap: anywhere; min-width: 8rem; }
.meta, small { color: #43585f; }
details { margin-top: .75rem; }
summary { cursor: pointer; }
@page { size: A4; margin: 14mm; }
@media print {
    body, article { background: white; color: black; }
    main, article { padding: 0; margin: 0; width: 100%; }
    article { border: 0; }
    article + article { break-before: page; }
    h2, h3 { break-after: avoid; }
    tr { break-inside: avoid; }
    nav { display: none; }
}
"""

PHASES = (("reference", "参考窗"), ("observed", "观测窗"))
DIRECTIONS = {"upstream": "上游调用告警服务", "downstream": "告警服务调用下游"}
HERE = Path(__file__).parent
EXAMPLE_EXPORTS = (HERE / "OPERATOR_DEVELOPMENT.json", HERE / "OPERATOR_FALLBACK.json")


def code(value):
    return f"<code>{escape(str(value))}</code>"


def render_edges(neighbor):
    rows = []
    examples = []
    for edge in neighbor["edges"]:
        call = f'{edge["caller"]} → {edge["callee"]}'
        for phase, label in PHASES:
            evidence = edge[phase]
            rows.append((call, DIRECTIONS[edge["direction"]], label,
                         evidence["trace_count"], evidence["link_count"]))
            sample = evidence["example"]
            if sample:
                examples.append(
                    f'<li>{escape(call)}（{label}） · trace {code(sample["trace_id"])} · '
                    f'父 span {code(sample["caller_span_id"])} · 子 span {code(sample["callee_span_id"])}</li>'
                )
    return (
        '<h3>直接调用证据</h3>'
        f'<p>用于排序的调用边在参考窗覆盖 {int(neighbor["reference_trace_count"])} 条去重 trace，'
        f'在观测窗覆盖 {int(neighbor["observed_trace_count"])} 条。各方向的 trace 可重叠。</p>'
        '<div class="data" tabindex="0" role="region" aria-label="调用边计数">'
        + table(("父服务 → 子服务", "相对告警服务", "窗口", "去重 trace 数", "父子 span 配对数"), rows)
        + '</div><details><summary>查看父子 span 样本</summary><ul>'
        + "".join(examples)
        + '</ul></details>'
    )


def render_case(case):
    evidence_id = case["id"]
    if not re.fullmatch(r"[0-9a-f]{12,64}", evidence_id):
        raise ValueError("证据 ID 必须为 12 到 64 位十六进制字符")
    seed = case["seed"]
    selected = case["selected_neighbor"]
    metric_candidates = "、".join(code(service) for service in case["metric_top2"]) or "缺失"
    seed_metric = next((row for row in case.get("metric_ranking", ()) if row["service"] == seed), None)
    alert_signal = (
        f'<p class="meta">首选服务的指标 {code(seed_metric["metric"])} · '
        f'参考中位数 {float(seed_metric["reference"]):.4g} · 观测中位数 {float(seed_metric["observed"]):.4g}</p>'
        if seed_metric else ""
    )
    windows = []
    for phase, label in PHASES:
        window = case["windows"][phase]
        windows.append(f'{label} [{window["start_unix_s"]}, {window["stop_unix_s"]})')
    if selected:
        neighbor = next(row for row in case["neighbors"] if row["service"] == selected)
        tied = any(
            row["service"] != selected
            and row["observed_trace_count"] == neighbor["observed_trace_count"]
            and row["reference_trace_count"] == neighbor["reference_trace_count"]
            for row in case["neighbors"]
        )
        tie_note = "另有邻居在两窗的支持数均相同，本次按服务名字典序选出。" if tied else ""
        decision = (
            '<div class="verdict"><strong>新增调查候选</strong>'
            f'<p>{code(selected)}。观测窗中与告警服务有直接跨服务父子 span 配对，'
            f'且位于指标前两名之外。按单条调用边的观测窗去重 trace 数排序，'
            f'同数时依次比较参考窗去重 trace 数与服务名。'
            f'{tie_note}'
            f'用下方调用边核对同一请求的状态、耗时和两端日志。</p></div>'
        )
        edges = render_edges(neighbor)
    else:
        if not seed:
            reason = "指标信号未提供首选服务。先核对告警指标和服务映射，取得告警服务后再查同一批请求的父子 span。"
        elif case.get("trace_scan_attempted") is False:
            reason = "本次没有可用的调用链记录。保留指标候选，按告警服务补采同一批请求的 trace。"
        else:
            reason = ("观测窗未采集到告警服务与指标前两名之外的服务之间的直接父子 span 配对。"
                      "保留现有指标候选，按告警服务补查同一批请求的父子 span、采样覆盖和两端日志。")
        decision = f'<div class="verdict fallback"><strong>未新增调查候选</strong><p>{reason}</p></div>'
        edges = '<p class="meta">本次没有可展示的新增候选调用边。</p>'
    return (
        f'<article id="e-{evidence_id}"><h2>证据 {code(evidence_id)}</h2>'
        f'<p>指标告警服务 {code(seed) if seed else "缺失"} · 指标前两名 {metric_candidates}</p>'
        + alert_signal
        + decision
        + f'<h3>调用链证据窗口</h3><p class="meta">{escape(" · ".join(windows))}（Unix 秒，左闭右开）</p>'
        + edges
    ) + '</article>'


def render(results, evidence_id=None):
    cases = results["cases"]
    if evidence_id is not None:
        cases = [case for case in cases if case["id"] == evidence_id]
    if not cases:
        raise ValueError("没有匹配的证据记录")
    articles = "\n".join(render_case(case) for case in cases)
    navigation = "".join(
        f'<a href="#e-{case["id"]}">{code(case["id"])}</a>' for case in cases
    )
    return (
        '<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>调用链候选发现</title><style>{STYLE}</style></head><body><main>'
        '<header><h1>调用链候选发现</h1>'
        '<p>从指标告警服务出发，沿观测窗已采集的直接父子 span 补充调查候选。'
        '候选用于安排核查顺序，故障归因仍待确认。</p></header>'
        f'<nav aria-label="跳转到证据">{navigation}</nav>'
        f'{articles}</main></body></html>\n'
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", action="append", type=Path, help="Operator JSON export, repeatable")
    parser.add_argument("--case", help="Only render the given opaque evidence ID")
    parser.add_argument("--output", type=Path, required=True, help="Output HTML path")
    args = parser.parse_args()
    try:
        cases = [
            case for path in (args.evidence or EXAMPLE_EXPORTS)
            for case in json.loads(path.read_text(encoding="utf-8-sig"))["cases"]
        ]
        if not args.evidence and not args.case:
            cases = [next(case for case in cases if bool(case["selected_neighbor"]) == added)
                     for added in (True, False)]
        args.output.write_text(render({"cases": cases}, args.case), encoding="utf-8", newline="\n")
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
