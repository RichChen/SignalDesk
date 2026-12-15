"""Reproducible API concurrency bench for resume/interview citations.

Starts nothing by itself: point ``--base-url`` at a running SignalDesk API
(default ``http://127.0.0.1:8000``). Records QPS and p50/p95/p99 for
``/api/health`` and ``/api/knowledge/search`` under 1 and N concurrent workers.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

OUT_JSON = Path(__file__).with_name("BENCH_API_RESULTS.json")
OUT_MD = Path(__file__).with_name("BENCH_API_RESULTS.md")


def _request(url: str, timeout: float) -> tuple[int, float]:
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            response.read()
            status = int(response.status)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
    except Exception:
        status = 0
    return status, (time.perf_counter() - started) * 1000.0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def run_case(url: str, *, concurrency: int, requests: int, timeout: float) -> dict[str, object]:
    latencies: list[float] = []
    statuses: list[int] = []
    lock = threading.Lock()

    def one(_: int) -> None:
        status, latency = _request(url, timeout)
        with lock:
            statuses.append(status)
            latencies.append(latency)

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(one, index) for index in range(requests)]
        for future in as_completed(futures):
            future.result()
    elapsed = max(1e-9, time.perf_counter() - started)
    ok = sum(1 for status in statuses if 200 <= status < 300)
    return {
        "concurrency": concurrency,
        "requests": requests,
        "ok": ok,
        "errors": requests - ok,
        "elapsed_s": round(elapsed, 4),
        "qps": round(ok / elapsed, 2),
        "p50_ms": round(_percentile(latencies, 0.50), 3),
        "p95_ms": round(_percentile(latencies, 0.95), 3),
        "p99_ms": round(_percentile(latencies, 0.99), 3),
        "mean_ms": round(statistics.mean(latencies), 3) if latencies else 0.0,
    }


def render_md(payload: dict[str, object]) -> str:
    lines = [
        "# API concurrency bench",
        "",
        f"Base URL: `{payload['base_url']}`",
        f"Captured: {payload['captured_at']}",
        "",
        "| endpoint | concurrency | requests | ok | QPS | p50 ms | p95 ms | p99 ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for case in payload["cases"]:  # type: ignore[index]
        lines.append(
            f"| {case['endpoint']} | {case['concurrency']} | {case['requests']} | "
            f"{case['ok']} | {case['qps']} | {case['p50_ms']} | {case['p95_ms']} | {case['p99_ms']} |"
        )
    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- Bench is client-side against a running API; it does not start Redis/Postgres.",
            "- `/api/health` is rate-limit exempt; knowledge search is a hot read path that may use the opt-in Redis cache.",
            "- Numbers are machine-local; re-run before citing in a resume.",
            "",
            "## Reproduce",
            "",
            "```powershell",
            "# terminal 1",
            ".\\.venv-lg\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000",
            "# terminal 2",
            ".\\.venv-lg\\Scripts\\python.exe experiments\\deploy\\bench_api.py",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--concurrency", default="1,8", help="comma-separated worker counts")
    args = parser.parse_args(argv)

    levels = [int(item.strip()) for item in args.concurrency.split(",") if item.strip()]
    query = urllib.parse.urlencode({"q": "dependency timeout", "limit": "3"})
    endpoints = {
        "health": f"{args.base_url.rstrip('/')}/api/health",
        "knowledge_search": f"{args.base_url.rstrip('/')}/api/knowledge/search?{query}",
    }

    # Probe once so a down API fails fast with a clear message.
    status, _ = _request(endpoints["health"], args.timeout)
    if status == 0:
        print(
            f"API not reachable at {args.base_url}. Start uvicorn first, or pass --base-url.",
            file=sys.stderr,
        )
        return 2

    cases = []
    for name, url in endpoints.items():
        for concurrency in levels:
            result = run_case(
                url, concurrency=concurrency, requests=args.requests, timeout=args.timeout
            )
            result["endpoint"] = name
            cases.append(result)
            print(
                f"{name} c={concurrency}: qps={result['qps']} "
                f"p50={result['p50_ms']} p95={result['p95_ms']} p99={result['p99_ms']}"
            )

    payload = {
        "base_url": args.base_url,
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cases": cases,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_md(payload), encoding="utf-8")
    print(f"wrote {OUT_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
