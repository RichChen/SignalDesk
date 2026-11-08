from types import SimpleNamespace

import pytest

from app.workflow_adapter import InProcessWorkflowAdapter, TemporalWorkflowAdapter, WorkflowUnavailable, build_workflow_adapter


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

