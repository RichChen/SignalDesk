"""Bounded, label-blind candidate discovery from captured span parent links."""

from collections import defaultdict


def _summarize_links(links):
    summary = {"trace_count": len({link[0] for link in links}), "link_count": len(links), "example": None}
    if links:
        summary["example"] = dict(zip(
            ("trace_id", "caller_span_id", "callee_span_id", "caller_start_us", "callee_start_us"),
            min(links),
        ))
    return summary


def discover(metric_ranked_services, spans, windows):
    """Return metric baselines and up to one extra service from a direct seed edge.

    Spans and windows use the formats returned by span_pair's read_spans and
    get_windows. Window membership is based on the caller's start time.
    """
    metric_top3 = list(dict.fromkeys(service for service in metric_ranked_services if service))[:3]
    metric_top2 = metric_top3[:2]
    seed = metric_top2[0] if metric_top2 else None
    bounds = {phase: windows[phase] for phase in ("reference", "observed")}
    links = defaultdict(list)
    if seed is not None:
        for (trace, callee_span), (caller_span, callee, _, callee_start, _, _) in spans.items():
            if not trace or not callee_span or not caller_span or caller_span == callee_span:
                continue
            caller_record = spans.get((trace, caller_span))
            if caller_record is None:
                continue
            _, caller, _, caller_start, _, _ = caller_record
            if not caller or not callee or caller == callee or seed not in (caller, callee):
                continue
            neighbor = callee if seed == caller else caller
            if neighbor in metric_top2:
                continue
            for phase, (low, high) in bounds.items():
                if low * 1_000_000 <= caller_start < high * 1_000_000:
                    links[caller, callee, phase].append((trace, caller_span, callee_span, caller_start, callee_start))

    def edge_rank(edge):
        return (-edge["observed"]["trace_count"], -edge["reference"]["trace_count"], edge["caller"], edge["callee"])

    by_neighbor = defaultdict(list)
    for caller, callee in sorted({(caller, callee) for caller, callee, _ in links}):
        direction = "downstream" if caller == seed else "upstream"
        neighbor = callee if caller == seed else caller
        by_neighbor[neighbor].append({
            "caller": caller,
            "callee": callee,
            "direction": direction,
            **{phase: _summarize_links(links[caller, callee, phase]) for phase in bounds},
        })

    neighbors = []
    for service, edges in by_neighbor.items():
        edges.sort(key=edge_rank)
        strongest = edges[0]
        if strongest["observed"]["trace_count"]:
            neighbors.append({
                "service": service,
                "observed_trace_count": strongest["observed"]["trace_count"],
                "reference_trace_count": strongest["reference"]["trace_count"],
                "edges": edges,
            })
    neighbors.sort(key=lambda neighbor: (
        -neighbor["observed_trace_count"], -neighbor["reference_trace_count"], neighbor["service"],
    ))
    selected_neighbor = neighbors[0]["service"] if neighbors else None
    return {
        "seed": seed,
        "metric_top2": metric_top2,
        "metric_top3": metric_top3,
        "graph_candidates": [*metric_top2, selected_neighbor] if selected_neighbor is not None else metric_top2.copy(),
        "selected_neighbor": selected_neighbor,
        "neighbors": neighbors,
        "windows": {phase: {"start_unix_s": low, "stop_unix_s": high} for phase, (low, high) in bounds.items()},
    }
