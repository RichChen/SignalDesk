# FSM versus LangGraph durable comparison

This is an apples-to-apples recovery experiment. Both adapters use the same
typed workflow state, the same SQLite checkpoint table, the same transition
semantics, the same approval signal, and the same idempotent side-effect key.
The only adapter difference is whether the next transition is dispatched by
the explicit loop or by langgraph==1.2.20.

## Contract

- Persistence: sqlite-checkpoints-v1
- Failure points: triage, evidence, verify, synthesize, approval
- Cases per adapter: 6 (normal plus one crash at each failure point)
- Duplicate test: normal case submits approval twice
- Side effect: one idempotent pause_latest_rollout record
- LangGraph was installed only in the ignored project .venv-lg for this run

## Results

| Adapter | Cases | Recovery correctness | Duplicate side-effect cases | Trace complete rate | p50 checkpoint writes |
|---|---:|---:|---:|---:|---:|
| Explicit FSM | 6 | 1.0000 | 0 | 1.0000 | 8 |
| LangGraph 1.2.20 | 6 | 1.0000 | 0 | 1.0000 | 8 |

Both adapters recovered every injected crash, resumed approval, preserved three
unique evidence citations, and emitted exactly one side effect in the duplicate
approval case. The experiment therefore establishes semantic parity for this
small contract. It does not establish throughput, operator ergonomics, durable
LangGraph checkpointer behavior, or production migration safety.

The common transition function is 46 lines and the LangGraph adapter adds 11
lines around it. This intentionally keeps policy and persistence outside the
framework. The result does not justify replacing the explicit FSM solely for
checkpoint correctness; LangGraph remains a possible model-orchestration
adapter when streaming, fan-out, or human interrupts reduce real application
code.

## Reproduction

Offline FSM control:

~~~powershell
python experiments/orchestration/durable_compare.py
~~~

LangGraph arm:

~~~powershell
.\.venv-lg\Scripts\python.exe experiments/orchestration/durable_compare.py
~~~

The raw rows are in DURABLE_COMPARE_RESULTS.json. The virtual environment is
ignored and is not part of the repository.
