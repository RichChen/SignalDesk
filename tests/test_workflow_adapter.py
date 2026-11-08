from types import SimpleNamespace

import pytest

from app.workflow_adapter import FallbackWorkflowAdapter, InProcessWorkflowAdapter, TemporalWorkflowAdapter, WorkflowUnavailable, build_workflow_adapter


class FakeEngine:
    def start(self, incident_id):
        return {"incident_id": incident_id, "status": "QUEUED"}


def test_default_adapter_is_offline_inprocess():
    settings = SimpleNamespace(workflow_backend="inprocess")
    adapter = build_workflow_adapter(settings, FakeEngine())
    assert isinstance(adapter, InProcessWorkflowAdapter)
    assert adapter.start_sync("inc-1")["incident_id"] == "inc-1"


def test_temporal_adapter_defers_optional_dependency():
    adapter = TemporalWorkflowAdapter()
    with pytest.raises(WorkflowUnavailable):
        adapter.pause_sync("workflow-1")


def test_temporal_selection_falls_back_when_optional_backend_is_unavailable():
    settings = SimpleNamespace(workflow_backend="temporal", temporal_target="127.0.0.1:1", temporal_namespace="default", temporal_task_queue="test")
    adapter = build_workflow_adapter(settings, FakeEngine())
    assert isinstance(adapter, FallbackWorkflowAdapter)
    result = adapter.start_sync("inc-2")
    assert result["incident_id"] == "inc-2"
    assert result["status"] == "QUEUED"
    assert "fallback_reason" in result

