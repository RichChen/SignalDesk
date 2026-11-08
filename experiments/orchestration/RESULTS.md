# Results

## Baseline

- Implementation: `fsm_spike.py`
- Runtime dependencies: Python standard library only
- Workflow: triage -> parallel evidence -> verify -> synthesize -> approval
- Pause/resume: JSON checkpoint restores state and continues after approval
- Crash/replay: evidence remains unique after a simulated process restart
- Test result: 2 tests pass

The baseline demonstrates that SignalDesk can define its control contract without an orchestration framework. It is intentionally small enough to serve as the reference implementation for any later LangGraph, OpenAI Agents SDK, or Pydantic Graph adapter.

## Framework capability gate

The initial interpreter had no `langgraph` or `langchain_core` installation. A follow-up capability gate installed `langgraph==1.2.20` and `langchain-core==1.7.6` in an isolated `experiments/orchestration/.venv-lg` and rewrote the same five nodes. See `LANGGRAPH_GATE.md`.

The follow-up should measure:

1. pause/resume correctness;
2. duplicate side-effect prevention;
3. checkpoint size and replay latency;
4. evidence completeness;
5. test and debugging surface.

Adoption gate: keep the framework only if it reduces orchestration code or failure-handling complexity without weakening explicit policy and evidence traceability.

