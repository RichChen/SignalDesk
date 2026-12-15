from experiments.rcaeval.candidate_discovery.rule import discover


def test_local_handoff_uses_measured_zero_and_ignores_paths_and_flat_signals(tmp_path):
    import pytest

    arrow = pytest.importorskip("pyarrow")
    parquet = pytest.importorskip("pyarrow.parquet")
    from scripts.discover_candidates import build_handoff

    metrics = tmp_path / "private-incident-metrics.parquet"
    traces = tmp_path / "private-incident-traces.parquet"
    readings = {"time": list(range(16)), "seed_cpu": [2] * 8 + [0] * 4 + [2] * 4}
    parquet.write_table(arrow.table(readings), metrics)
    parquet.write_table(arrow.table({
        "traceID": ["request", "request"], "spanID": ["parent", "child"],
        "parentSpanID": [None, "parent"], "serviceName": ["upstream", "seed"],
        "operationName": ["send", "receive"], "startTime": [8_000_000, 8_000_001],
        "startTimeMillis": [8000, 8000], "duration": [10, 5], "statusCode": [None, None],
    }), traces)

    packet, html = build_handoff(metrics, traces)
    assert packet["graph_candidates"] == ["seed", "upstream"]
    assert packet["metric_ranking"][0]["observed"] == 0
    assert "private-incident" not in html
    assert packet["id"] in html and "upstream" in html

    readings["seed_cpu"] = [2] * 16
    parquet.write_table(arrow.table(readings), metrics)
    flat, _ = build_handoff(metrics, traces)
    assert flat["seed"] is None and flat["graph_candidates"] == []

WINDOWS = {"reference": (10, 20), "observed": (30, 40)}


def add_link(spans, trace, caller, callee, second=30, suffix=""):
    caller_span = f"caller{suffix}"
    callee_span = f"callee{suffix}"
    start = second * 1_000_000
    spans[trace, caller_span] = (None, caller, "call", start, start + 100, None)
    spans[trace, callee_span] = (caller_span, callee, "receive", start + 1, start + 99, None)


def test_discovery_keeps_top_two_and_uses_distinct_traces_on_direct_seed_edges():
    spans = {}
    for suffix in range(4):
        add_link(spans, "shared-trace", "seed", "many-spans", suffix=str(suffix))
    add_link(spans, "up-2", "upstream", "seed")
    add_link(spans, "up-1", "upstream", "seed")
    add_link(spans, "down-1", "seed", "upstream")
    add_link(spans, "hop-2", "upstream", "two-hops")
    add_link(spans, "top2", "seed", "second")

    result = discover(["seed", "second", "metric-third", "metric-fourth"], spans, WINDOWS)

    assert result["metric_top2"] == ["seed", "second"]
    assert result["metric_top3"] == ["seed", "second", "metric-third"]
    assert result["graph_candidates"] == ["seed", "second", "upstream"]
    assert result["selected_neighbor"] == "upstream"
    upstream, many_spans = result["neighbors"]
    assert upstream["observed_trace_count"] == 2
    assert [edge["direction"] for edge in upstream["edges"]] == ["upstream", "downstream"]
    upstream_edge = upstream["edges"][0]
    assert (upstream_edge["caller"], upstream_edge["callee"]) == ("upstream", "seed")
    assert upstream_edge["observed"]["example"] == {
        "trace_id": "up-1", "caller_span_id": "caller", "callee_span_id": "callee",
        "caller_start_us": 30_000_000, "callee_start_us": 30_000_001,
    }
    assert many_spans["edges"][0]["observed"]["link_count"] == 4
    assert many_spans["observed_trace_count"] == 1
    assert result == discover(["seed", "second", "metric-third"], dict(reversed(list(spans.items()))), WINDOWS)


def test_discovery_ties_use_reference_then_name_and_windows_are_half_open():
    spans = {}
    for service in ("alpha", "delta", "gamma"):
        add_link(spans, f"obs-{service}", "seed", service)
    for service in ("delta", "gamma"):
        add_link(spans, f"ref-{service}", "seed", service, second=10)
    add_link(spans, "ref-end", "seed", "alpha", second=20)
    add_link(spans, "obs-end", "seed", "alpha", second=40)
    add_link(spans, "ref-only", "seed", "reference-only", second=10)

    result = discover(["seed"], spans, WINDOWS)

    assert result["graph_candidates"] == ["seed", "delta"]
    assert [row["service"] for row in result["neighbors"]] == ["delta", "gamma", "alpha"]
    assert result["neighbors"][2]["observed_trace_count"] == 1
    assert result["neighbors"][2]["reference_trace_count"] == 0
    assert result["windows"] == {
        "reference": {"start_unix_s": 10, "stop_unix_s": 20},
        "observed": {"start_unix_s": 30, "stop_unix_s": 40},
    }


def test_discovery_requires_matched_nonempty_identifiers_and_a_metric_seed():
    spans = {}
    add_link(spans, "different-trace", "seed", "neighbor")
    spans["other-trace", "callee"] = spans.pop(("different-trace", "callee"))
    add_link(spans, "", "seed", "missing-trace")
    add_link(spans, "missing-id", "seed", "missing-span")
    spans["missing-id", ""] = spans.pop(("missing-id", "callee"))
    add_link(spans, "internal", "seed", "seed")

    result = discover(["seed", "seed", "second"], spans, WINDOWS)

    assert result["graph_candidates"] == ["seed", "second"]
    assert result["neighbors"] == []
    assert result["selected_neighbor"] is None
    assert discover([], spans, WINDOWS)["graph_candidates"] == []
