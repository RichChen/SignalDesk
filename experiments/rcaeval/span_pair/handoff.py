"""Render an offline, printable Chinese handoff from a span-pair audit."""

import argparse
from html import escape
import json
from pathlib import Path


STYLE = """
* { box-sizing: border-box; }
body { max-width: 55rem; padding: 2rem; margin: auto; color: #162832;
       font: 16px/1.65 system-ui, 'Microsoft YaHei', sans-serif; }
h1, h2 { line-height: 1.3; }
h1 { margin-bottom: .5rem; }
h2 { border-bottom: 1px solid #90a5b1; padding-bottom: .3rem; margin-top: 1.4rem; }
code { overflow-wrap: anywhere; }
table { border-collapse: collapse; width: 100%; }
th, td { border-bottom: 1px solid #b4c2c9; text-align: left; padding: .35rem .5rem; }
th:last-child, td:last-child { text-align: right; }
.verdict { border-left: .3rem solid #2a5c72; padding: .4rem .8rem; }
@page { size: A4; margin: 14mm; }
@media print {
    body { padding: 0; color: black; font-size: 10pt; }
    article + article { break-before: page; }
    h2 { break-after: avoid; }
    tr { break-inside: avoid; }
}
"""

EMAIL_RPC = "hipstershop.EmailService/SendOrderConfirmation"
ROUTES = {
    ("checkoutservice", "hipstershop.CheckoutService/PlaceOrder"): "结账 · PlaceOrder",
    ("checkoutservice", EMAIL_RPC): "结账端 · 确认邮件 RPC",
    ("emailservice", "/" + EMAIL_RPC): "邮件端 · 确认邮件 RPC",
}
PAIR_EDGE = "checkoutservice->emailservice"


def table(headers, rows):
    heading = "".join(f'<th scope="col">{escape(header)}</th>' for header in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{heading}</tr></thead><tbody>{body}</tbody></table>"


def format_p90(value):
    return "缺失" if value is None else f"{value / 1000:.3f}".rstrip("0").rstrip(".")


def render_case(case):
    coverage = []
    durations = []
    edge_coverage = []
    windows = []
    route_rows = []
    for key, label in (("reference", "参考"), ("observed", "观测")):
        window = case["windows"][key]
        windows.append(f'{label} [{window["start_unix_s"]}, {window["stop_unix_s"]})')
        services = window["services"]
        routes = []
        for (service, operation), route in ROUTES.items():
            row = services.get(service, {}).get("operations", {}).get(operation, {})
            routes.append(row)
            codes = "，".join(f"{code}（{count}）" for code, count in row.get("status_codes", {}).items())
            coverage.append((label, route, row.get("spans", 0), codes or "缺失"))
            durations.append((label, route, *(format_p90(row.get(field)) for field in (
                "duration_p90_us", "child_overlap_p90_us", "exclusive_p90_us"
            ))))
        route_rows.append(routes)
        edge = window["edges"].get(PAIR_EDGE, {}).get("caller_operations", {}).get(EMAIL_RPC, {})
        edge_coverage.append((label, edge.get("parent_spans", 0), edge.get("eligible_parent_spans", routes[1].get("spans", 0)),
                              window["captured_trace_ids_with_all_services"]))

    case_name = escape(case["case"])
    case_id = escape(case["id"])
    first = escape(case["baseline_prediction"] or "未给出")
    gold = escape(case["gold_service"] or "未标注")
    source = escape(case["source"]["sha256"])
    before, after = route_rows
    (_, before_links, before_eligible, _), (_, after_links, after_eligible, _) = edge_coverage
    if after[1].get("status_codes", {}).get("14") and after_links * before_eligible < before_links * after_eligible:
        finding = "结账端确认邮件 RPC 记录了状态码 14，观测窗可配到邮件端的样本很少。邮件端故障位置未知。"
        next_step = "按结账端状态码 14 的请求核对邮件端入口日志和传输层错误，确认请求是否到达服务端。"
    elif (
        after_links == after_eligible > 0 and before_links == before_eligible > 0
        and before[2].get("duration_p90_us") is not None
        and after[2].get("duration_p90_us") == before[2]["duration_p90_us"]
        and all(before[0].get(metric) is not None and after[0].get(metric) is not None
                and after[0][metric] > before[0][metric]
                for metric in ("child_overlap_p90_us", "exclusive_p90_us"))
    ):
        finding = "邮件端确认 RPC 耗时 P90 持平。结账端 PlaceOrder 的重叠和剩余耗时均上升，值得沿结账链路排查。"
        next_step = "按同一 trace 核对 PlaceOrder 中计时上升的子调用，再补查结账端未被子调用覆盖的时间。"
    else:
        finding = "按采集覆盖评估两个窗口的计时可比性。"
        next_step = "先按告警接口补采同一批请求的调用边、状态和采样覆盖，再比较计时。"
    return (
        f'<article><h1>调用链值班交接单</h1><p>案例 <code>{case_id}</code></p>'
        f'<p>Unix 秒，左闭右开。{escape("；".join(windows))}。</p>'
        f'<p class="verdict"><strong>归因待核查。</strong> 指标首选 <code>{first}</code>。'
        f'{finding}</p>'
        '<h2>采集覆盖</h2>'
        + table(("窗口", "接口", "已采集 span 数", "span 状态码（条数）"), coverage)
        + table(("窗口", "配到邮件端的结账 RPC 数", "结账端邮件 RPC 数", "覆盖两服务的 trace 数"), edge_coverage)
        + '<h2>计时证据</h2>'
        + table(("窗口", "接口", "总耗时 P90（ms）", "子调用重叠 P90（ms）", "扣除重叠后 P90（ms）"), durations)
        + '<h2>缺口与接班核查</h2>'
        f'<p>“缺失”表示没有可统计的观测。窗口内计数为零只描述当前采集。{next_step}</p>'
        f'<p>原始 trace SHA-256 <code>{source}</code></p>'
        f'<details><summary>展开回放对照</summary><p>数据集案例 <code>{case_name}</code>。'
        f'注入服务 <code>{gold}</code>。</p></details></article>'
    )


def render(results, case_id=None):
    cases = results["cases"]
    if case_id is not None:
        cases = [case for case in cases if case_id in (case["id"], case["case"])]
    if not cases:
        raise ValueError("没有匹配的核查案例")
    return (
        '<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>调用链值班交接单</title><style>{STYLE}</style></head><body><main>'
        + "\n".join(render_case(case) for case in cases)
        + "</main></body></html>\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path(__file__).with_name("RESULTS.json"))
    parser.add_argument("--case", help="Only render the given case ID or case name")
    parser.add_argument("--output", type=Path, required=True, help="Output HTML path")
    args = parser.parse_args()
    try:
        results = json.loads(args.results.read_text(encoding="utf-8-sig"))
        args.output.write_text(render(results, args.case), encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
