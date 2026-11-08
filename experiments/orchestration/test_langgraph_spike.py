from langgraph_spike import run_spike


def test_langgraph_checkpoint_interrupt_resume():
    result = run_spike()
    assert result["status"] == "COMPLETED"
    assert result["evidence_count"] == 3
    assert result["unique_citations"] == 3
    assert result["event_count"] == 5

