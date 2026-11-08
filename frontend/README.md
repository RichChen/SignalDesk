# SignalDesk frontend

Static dashboard for the SignalDesk incident intelligence demo. It is intentionally dependency-free: open `index.html` directly, or serve the repository with the backend to let it read `/api/demo`.

The UI falls back to an offline fixture when the API is unavailable. The fixture makes the product story visible in a fresh clone and keeps the demo deterministic for screenshots and portfolio reviews.

When the FastAPI backend is running, the dashboard also exposes knowledge search with citations, B0 memory review transitions, and the deterministic specialist investigation endpoint. These controls are intentionally read-only or approval-gated; the UI does not call a model directly.
