import importlib.util

import pytest

from durable_compare import STEPS, run_adapter


@pytest.mark.parametrize("fail_at", [None, *STEPS])
def test_fsm_recovers_every_failure_point(fail_at):
    result = run_adapter("fsm", fail_at, duplicate_approval=fail_at is None)
    assert result["status"] == "COMPLETED"
    assert result["evidence_count"] == 3
    assert result["side_effect_count"] == 1
    assert result["trace_complete"] is True


@pytest.mark.skipif(importlib.util.find_spec("langgraph") is None, reason="optional LangGraph environment")
def test_langgraph_matches_durable_contract():
    result = run_adapter("langgraph", "evidence", duplicate_approval=False)
    assert result["status"] == "COMPLETED"
    assert result["evidence_count"] == 3
    assert result["side_effect_count"] == 1
    assert result["trace_complete"] is True
