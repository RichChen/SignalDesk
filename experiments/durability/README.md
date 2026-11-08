# Durability spike

This spike models the contract a durable workflow engine must provide for SignalDesk: journaled state, crash recovery, idempotent evidence, approval waits, duplicate webhook handling, and duplicate approval handling.

The current environment has Docker but no `temporalio` Python package and no local Temporal server image. The executable therefore uses a standard-library append-only journal to validate the failure semantics without pretending it is a Temporal benchmark. The next gate is to run the same cases against a pinned Temporal server and compare recovery and operational cost.

```powershell
python experiments\durability\durable_spike.py
python -m pytest -q experiments\durability\test_durable_spike.py
```

