# Public references reviewed

These repositories were reviewed as design references only; SignalDesk is an independent implementation.

- [Smokejumper](https://github.com/artinrexhepii/smokejumper) — evidence-cited, read-only incident investigation with pluggable telemetry and a dashboard.
- [Incident Commander](https://github.com/giammbo/incident-commander) — incident lifecycle, timeline, dependency context, and postmortem workflow.
- [Opsrun](https://github.com/Leo-Galli/opsrun) — operational runbooks represented as executable steps.
- [LangGraph FastAPI Starter](https://github.com/IgnazioDS/langgraph-fastapi-starter) — production-shaped API boundaries, persistence, auth, and agent orchestration seams.

The project deliberately starts smaller: SQLite and deterministic adapters make the demo easy to run and inspect, while the interfaces leave room for Postgres, Prometheus/Loki, a queue, and a model provider in later iterations.

