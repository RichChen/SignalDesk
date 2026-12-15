# API concurrency bench

Base URL: `http://127.0.0.1:8000`
Captured: 2026-12-15T02:49:09Z

| endpoint | concurrency | requests | ok | QPS | p50 ms | p95 ms | p99 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| health | 1 | 60 | 60 | 74.16 | 15.283 | 16.1 | 16.869 |
| health | 8 | 60 | 60 | 737.76 | 5.96 | 28.938 | 30.174 |
| knowledge_search | 1 | 60 | 60 | 66.96 | 15.474 | 19.344 | 37.265 |
| knowledge_search | 8 | 60 | 60 | 543.34 | 10.175 | 28.851 | 32.983 |

## Notes

- Bench is client-side against a running API; it does not start Redis/Postgres.
- `/api/health` is rate-limit exempt; knowledge search is a hot read path that may use the opt-in Redis cache.
- Numbers are machine-local; re-run before citing in a resume.

## Reproduce

```powershell
# terminal 1
.\.venv-lg\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# terminal 2
.\.venv-lg\Scripts\python.exe experiments\deploy\bench_api.py
```
