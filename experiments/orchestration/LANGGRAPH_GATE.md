# LangGraph capability gate

This is an apples-to-apples spike against `fsm_spike.py`, not a production integration.

## Environment

- Python 3.13.9
- `langgraph==1.2.20`
- `langchain-core==1.7.6`
- `pytest` installed only inside `experiments/orchestration/.venv-lg`
- No model provider or external service

## Implementation

`langgraph_spike.py` reproduces the same five nodes as the dependency-free reference:

```text
triage → evidence → verify → synthesize → approval
```

It uses `StateGraph`, `InMemorySaver`, and `interrupt()` / `Command(resume=...)`. The graph pauses with a structured approval payload, resumes on the same thread ID, preserves three unique evidence citations, and completes with five events.

## Result

```json
{
  "status": "COMPLETED",
  "evidence_count": 3,
  "unique_citations": 3,
  "event_count": 5,
  "interrupt_payload": {
    "action": "pause_latest_rollout",
    "reason": "medium-risk operational change"
  }
}
```

The LangGraph test passes. This demonstrates that LangGraph can express the required checkpoint/interrupt/resume semantics. It does not yet establish a production advantage over the explicit FSM: both implementations are tiny, and the spike uses an in-memory checkpointer rather than a durable store.

## Adoption decision

Keep LangGraph as a viable model-orchestration adapter. Do not make it the policy authority or replace Temporal with it. The next comparison should use the same Postgres-backed persistence, parallel evidence fan-out, failure injection, and trace schema for both implementations. If LangGraph reduces the amount of retry/checkpoint/HITL code without weakening policy visibility, use it inside the SignalDesk workflow; otherwise keep the explicit FSM.

