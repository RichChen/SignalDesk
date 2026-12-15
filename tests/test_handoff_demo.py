from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.telemetry import TelemetryObservation
from scripts.handoff_demo import CASES, ROOT, V2_CASE_ID, RecordedMetricRule, RecordedOutcomeContext


# Run the entry point in a fresh process so its environment configures app.main
# before any test can import it. Serve the actual routes without reserving a port.
PROBE = """
import json
import runpy
import sys
import urllib.request
from pathlib import Path
from urllib.error import URLError

import uvicorn
from fastapi.testclient import TestClient


external_requests = []
workload_reads = []
read_text = Path.read_text
trace_reads = []
read_bytes = Path.read_bytes


def record_trace_read(path):
    if path.name.endswith('.spans.json.gz'):
        trace_reads.append(path.name)
    return read_bytes(path)


def deny_external_request(*args, **kwargs):
    external_requests.append(True)
    raise URLError('The demo attempted an external request')


def record_workload_read(path, *args, **kwargs):
    if path.name == 'handoff_v2_workload.json':
        workload_reads.append(path)
    return read_text(path, *args, **kwargs)


def probe(app, *, host, port):
    from app import main

    assert host == '127.0.0.1'
    assert main.settings.llm_base_url == main.settings.llm_api_key == ''
    with TestClient(app) as client:
        incidents = client.get('/api/incidents').json()
        cards = {}
        for incident in incidents:
            case_id = incident['id']
            incident_response = client.get('/api/incidents/' + case_id)
            incident_response.raise_for_status()
            incident = incident_response.json()
            run_id = incident['runs'][0]['id']
            response = client.get('/api/runs/' + run_id + '/handoff')
            response.raise_for_status()
            verification = client.get('/api/incidents/' + case_id + '/evidence/verify')
            verification.raise_for_status()
            assert verification.json()['valid']
            cards[case_id] = response.json()
        assert not trace_reads
        if '--discovery' in sys.argv:
            for case_id, card in list(cards.items()):
                assert card['trace_discovery_available'] and 'trace_discovery_result' not in card
                route = '/api/runs/' + card['run_id']
                first = client.get(route + '/trace-discovery')
                first.raise_for_status()
                assert client.get(route + '/trace-discovery').json() == first.json()
                reopened = client.get(route + '/handoff').json()
                assert reopened.pop('trace_discovery_result') == first.json() and reopened == card
                cards[case_id]['trace_discovery_result'] = first.json()
            assert sorted(trace_reads) == sorted(key + '.spans.json.gz' for key in cards)
    assert not external_requests
    assert len(workload_reads) == int('--v2' in sys.argv)
    print('PROBE ' + json.dumps(cards), flush=True)


urllib.request.urlopen = deny_external_request
Path.read_text = record_workload_read
Path.read_bytes = record_trace_read
uvicorn.run = probe
runpy.run_module('scripts.handoff_demo', run_name='__main__')
"""


def run_demo(tmp_path: Path, *args: str) -> dict:
    existing_database = tmp_path / "existing.db"
    existing_database.write_bytes(b"existing database sentinel")
    result = subprocess.run(
        [sys.executable, "-c", PROBE, *args],
        cwd=ROOT,
        env={
            **os.environ,
            "SIGNALDESK_DB_PATH": str(existing_database),
            "SIGNALDESK_LLM_BASE_URL": "https://example.invalid",
            "SIGNALDESK_LLM_API_KEY": "demo-sentinel",
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert existing_database.read_bytes() == b"existing database sentinel"
    probe_line = next(line for line in result.stdout.splitlines() if line.startswith("PROBE "))
    cards = json.loads(probe_line.removeprefix("PROBE "))
    for case_id, card in cards.items():
        assert f"/?incident={case_id}&run={card['run_id']}#handoff" in result.stdout
    return cards


def test_default_handoff_demo_preserves_both_v1_cases(tmp_path):
    cards = run_demo(tmp_path)
    assert cards.keys() == CASES.keys()
    assert cards["01a6bb3ad12c8137"]["status"] == "ABSTAINED"
    assert cards["00bc37632f473923"]["status"] == "AWAITING_APPROVAL"
    for card in cards.values():
        assert {row["source"] for row in card["evidence"]} == {"metrics:early"}
        assert "direction_review" not in card


def test_discovery_handoff_computes_both_recorded_outcomes_on_demand(tmp_path):
    cards = run_demo(tmp_path, "--discovery")
    sources = ROOT / "experiments/rcaeval/candidate_discovery"
    expected = [
        json.loads((sources / name).read_bytes())["cases"][0]
        for name in ("OPERATOR_DEVELOPMENT.json", "OPERATOR_FALLBACK.json")
    ]
    assert set(cards) == {case["id"] for case in expected}
    for case in expected:
        card = cards[case["id"]]
        assert card["status"] == "ABSTAINED" and card["diagnosis"] is None and card["actions"] == []
        result = card["trace_discovery_result"]["discovery"]
        for field in ("id", "seed", "metric_top2", "graph_candidates", "neighbors", "selected_neighbor", "windows"):
            assert result[field] == case[field]


def test_v2_handoff_demo_keeps_recorded_candidates_and_abstains(tmp_path):
    cards = run_demo(tmp_path, "--v2")
    assert cards.keys() == {V2_CASE_ID}
    card = cards[V2_CASE_ID]
    assert card["diagnosis"] is None
    assert card["status"] == "ABSTAINED"
    assert card["actions"] == []
    assert "ts-auth-service" not in json.dumps(card)
    first, second = card["candidates"]
    assert (first["service"], first["metric"], first["reference"], first["observed"]) == (
        "ts-preserve-service", "ts-preserve-service_latency-90", 0.9, 0.475,
    )
    assert second["service"] == "ts-preserve-other-service"
    assert (
        "total and failed ingress request counts for ts-preserve-service and ts-preserve-other-service"
        in card["next_step"]
    )
    early, followup = card["evidence"]
    assert early["source"] == "metrics:early"
    assert followup["source"] == "metrics:followup"
    assert "ts-preserve-service workload median 0.133 to 0.133" in followup["detail"]
    assert "ts-preserve-other-service workload median 0.067 to 0.067" in followup["detail"]
    assert "did not capture per-candidate failure rates or matched request traces" in followup["detail"]
    review = card["direction_review"]
    assert review["direction"] == "decreased"
    assert review["evidence_id"] == early["id"]
    query = review["followup"]
    assert query["status"] == "recorded"
    assert query["evidence_id"] == followup["id"]
    assert [reading["metric"] for reading in query["readings"]] == [
        "ts-preserve-service_workload", "ts-preserve-other-service_workload",
    ]
    assert query["missing"] == ["per-candidate failure rates", "matched request traces"]


@pytest.mark.parametrize(("readings", "retained"), [
    ([{"service": "first", "metric": "first_error", "reference": 0, "observed": 0.1}], True),
    ([{"service": "first", "metric": "first_error", "reference": 0.1, "observed": 0.1}], False),
    ([], False),
    ([{"service": "first", "metric": "first_workload", "reference": 5, "observed": 10}], False),
], ids=["error-rise", "flat-error", "missing-signals", "workload-only"])
def test_direction_review_keeps_supported_prediction_only_with_rising_error(readings, retained):
    early = TelemetryObservation("metrics:early", "Early window", "", 1.0, {
        "window": "early",
        "direction_review": True,
        "scores": {
            "first": {"metric": "first_latency-90", "reference": 0.9, "observed": 0.475, "score": 8.0},
            "second": {"metric": "second_latency-50", "reference": 0.4, "observed": 0.6, "score": 4.5},
        },
    })
    followup = TelemetryObservation("metrics:followup", "Same-window context", "", 1.0, {
        "window": "early", "basis_source": "metrics:early", "check": "outcome_context", "readings": readings,
    })
    result = RecordedMetricRule().synthesize({}, [early, followup], [])
    assert (result.abstention_detail is None) == retained
    assert result.citations == ["metrics:early", "metrics:followup"]


@pytest.mark.parametrize(("observed", "runner_up_score"), [(1.1, 4.5), (0.475, 7.9)], ids=["rising-latency", "ambiguous-rank"])
def test_connector_does_not_read_followup_without_trigger(monkeypatch, observed, runner_up_score):
    def unexpected_query(*args):
        pytest.fail("The connector queried without a supported falling latency percentile")

    monkeypatch.setattr("scripts.handoff_demo.read_recorded_workload", unexpected_query)
    connector = RecordedOutcomeContext({V2_CASE_ID: {
        "first": {"metric": "first_latency-90", "reference": 0.9, "observed": observed, "score": 8.0},
        "second": {"metric": "second_latency-50", "reference": 0.4, "observed": 0.6, "score": runner_up_score},
    }})
    assert [row.source for row in connector.inspect({"id": V2_CASE_ID})] == ["metrics:early"]
