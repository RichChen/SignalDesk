# FSM vs orchestration framework spike

This experiment is the smallest control-flow baseline for SignalDesk. It uses a dependency-free explicit FSM with five nodes:

`triage -> evidence fan-out -> verify -> synthesize -> approval`

The baseline checks the properties a framework must preserve: typed state, parallel read-only evidence collection, a human interrupt, JSON checkpoint/replay, and no duplicate evidence after a simulated crash.

Run from this directory:

```powershell
python -m pytest -q
python fsm_spike.py
```

The capability gate in `LANGGRAPH_GATE.md` confirms that LangGraph can express interrupt/checkpoint/resume. The durable comparison in `DURABLE_COMPARE_RESULTS.md` runs both adapters against the same SQLite checkpoint table and fault-injection cases. It uses an ignored project `.venv-lg` with `langgraph==1.2.20`; the default FSM path stays dependency-free.

