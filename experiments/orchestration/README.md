# FSM vs orchestration framework spike

This experiment is the smallest control-flow baseline for SignalDesk. It uses a dependency-free explicit FSM with five nodes:

`triage -> evidence fan-out -> verify -> synthesize -> approval`

The baseline checks the properties a framework must preserve: typed state, parallel read-only evidence collection, a human interrupt, JSON checkpoint/replay, and no duplicate evidence after a simulated crash.

Run from this directory:

```powershell
python -m pytest -q
python fsm_spike.py
```

The current environment has no `langgraph` or `langchain_core` package installed. A framework comparison is therefore recorded as a capability gate in `RESULTS.md`; this spike does not install a large dependency just to produce an artificial benchmark.

