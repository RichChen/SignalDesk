"""Offline ablation: lexical vs A0-RRF vs Markdown-chunk + RRF + lexical rerank.

Uses long multi-section runbooks and multi-ticket queries. Does **not** change the
G-01 default path; results are written beside this script for honest latency/quality
comparison.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.retrieval import (  # noqa: E402
    ChunkedHybridRetriever,
    LexicalOverlapReranker,
    _TfidfFallback,
    _cosine,
    _tokens,
    rrf_fuse,
)

OUT_JSON = Path(__file__).with_name("CHUNK_RERANK_ABLATION_RESULTS.json")
OUT_MD = Path(__file__).with_name("CHUNK_RERANK_ABLATION_RESULTS.md")


@dataclass(frozen=True)
class Doc:
    id: str
    service: str
    title: str
    body: str
    relevant_heading: str


@dataclass(frozen=True)
class Ticket:
    id: str
    service: str
    text: str
    expected_doc: str
    expected_heading: str


def _pad(label: str, n: int = 40) -> str:
    """Boilerplate that shares on-call vocabulary across docs (lexical distractors)."""

    return "\n".join(
        f"{label} note {i}: collect deploy diff, latency charts, retry headers, "
        f"error rate, pause_rollout discussion, and handoff timestamps."
        for i in range(n)
    )


def build_corpus() -> tuple[list[Doc], list[Ticket]]:
    """Long Markdown docs: relevant answer buried under shared-vocabulary distractors."""

    docs = [
        Doc(
            id="rb-notification",
            service="notification-api",
            title="notification-api on-call runbook",
            relevant_heading="Dependency timeout after rollout",
            body=f"""# Overview
The notification-api fans out email and push jobs.

## Capacity planning
{_pad("capacity")}

## Dependency timeout after rollout
Unique signal: after the latest release, clients miss deadlines while waiting on the
renderer. Marker term `rendertail-p95`. Attach renderer latency and upstream 5xx
before you pause traffic.

## Cost and token budgets
{_pad("cost")}

## Permissions
{_pad("acl")}
""",
        ),
        Doc(
            id="rb-events",
            service="events-worker",
            title="events-worker backlog playbook",
            relevant_heading="Consumer retry storm",
            body=f"""# Scope
Partitioned consumers for partner webhooks.

## Scaling notes
{_pad("scale")}

## Consumer retry storm
Unique signal: one partition keeps requeueing partner failures and lag age climbs.
Marker term `retrycascade-hotpart`. Retries amplify the backlog; adding more workers
does nothing. Inspect dead-letter growth.

## Deploy hygiene
{_pad("deploy")}
""",
        ),
        Doc(
            id="rb-search",
            service="search-index",
            title="search-index freshness guide",
            relevant_heading="Index worker starvation",
            body=f"""# Freshness SLO
Index lag should stay under five minutes.

## Hardware watch
{_pad("disk")}

## Index worker starvation
Unique signal: freshness slipped after the node pressure window; indexer looked stuck
because scheduled indexing windows were skipped. Marker term `indexstarve-segcheck`.
Confirm segments before restart.

## Query planner
{_pad("planner")}
""",
        ),
        Doc(
            id="rb-auth",
            service="auth-gateway",
            title="auth-gateway denial runbook",
            relevant_heading="Permission drift on tool accounts",
            body=f"""# Auth gateway
Issues tokens for internal tools.

## Certificate rotation
{_pad("tls")}

## Permission drift on tool accounts
Unique signal: a tooling identity suddenly cannot write incidents after the IAM edit.
Marker term `iamdrift-minpriv`. Restore the minimum permission set after the accidental
IAM removal.

## Rate limits
{_pad("ratelimit")}
""",
        ),
        Doc(
            id="rb-profile",
            service="profile-api",
            title="profile-api incident notes",
            relevant_heading="Rollout regression checklist",
            body=f"""# Profile API
User profile reads and writes.

## Caching
{_pad("cache")}

## Rollout regression checklist
Unique signal: only the new build is erroring; the previous version still looks healthy.
Marker term `canarydelta-buildonly`. Canary is worse than baseline — gather the deploy
evidence before pause_rollout.

## Storage
{_pad("storage")}
""",
        ),
        Doc(
            id="rb-multi-ticket",
            service="notification-api",
            title="multi-ticket composite handbook",
            relevant_heading="Cross-service timeout correlation",
            body=f"""# Multi-ticket desk
Shared procedures when several tickets open at once.

## Noise filters
{_pad("noise")}

## Cross-service timeout correlation
Unique signal: two desks opened tickets in the same outage window and may share a cause.
Marker term `sharedwindow-tscheck`. Do not assign two owners until the shared outage
timestamps are checked.

## Handoff template
{_pad("handoff")}
""",
        ),
        # Same service as notification docs so service filters do not trivially separate them.
        Doc(
            id="rb-notification-noise",
            service="notification-api",
            title="notification-api generic ops pages",
            relevant_heading="Generic ops",
            body="\n".join(
                [
                    "# Generic ops",
                    *[
                        f"generic note {i}: after the latest release, clients miss deadlines while waiting; "
                        f"two desks opened tickets in the same outage window; pause traffic; "
                        f"deploy diff, latency charts, retry headers, error rate, pause_rollout."
                        for i in range(80)
                    ],
                    "## Generic ops",
                    "More shared vocabulary without the concrete renderer or timestamp procedure.",
                ]
            ),
        ),
        Doc(
            id="rb-events-noise",
            service="events-worker",
            title="events-worker generic ops pages",
            relevant_heading="Generic ops",
            body="\n".join(
                [
                    "# Generic ops",
                    *[
                        f"events noise {i}: one partition keeps requeueing; lag age climbs; "
                        f"adding more workers; retries; backlog; deploy diff; error rate."
                        for i in range(80)
                    ],
                ]
            ),
        ),
        Doc(
            id="rb-search-noise",
            service="search-index",
            title="search-index generic ops pages",
            relevant_heading="Generic ops",
            body="\n".join(
                [
                    "# Generic ops",
                    *[
                        f"search noise {i}: freshness slipped; node pressure window; indexer looked stuck; "
                        f"scheduled indexing windows; confirm segments; restart; deploy diff."
                        for i in range(80)
                    ],
                ]
            ),
        ),
        Doc(
            id="rb-auth-noise",
            service="auth-gateway",
            title="auth-gateway generic ops pages",
            relevant_heading="Generic ops",
            body="\n".join(
                [
                    "# Generic ops",
                    *[
                        f"auth noise {i}: tooling identity; cannot write incidents; IAM edit; "
                        f"minimum permission set; accidental IAM removal; deploy diff."
                        for i in range(80)
                    ],
                ]
            ),
        ),
        Doc(
            id="rb-profile-noise",
            service="profile-api",
            title="profile-api generic ops pages",
            relevant_heading="Generic ops",
            body="\n".join(
                [
                    "# Generic ops",
                    *[
                        f"profile noise {i}: only the new build is erroring; previous version healthy; "
                        f"canary worse than baseline; gather deploy evidence; pause_rollout."
                        for i in range(80)
                    ],
                ]
            ),
        ),
    ]

    # Paraphrases deliberately avoid copying the unique heading keywords so whole-doc
    # lexical ranking is pulled toward the shared distractor vocabulary, while chunking
    # can still surface the buried section that holds the concrete procedure.
    tickets = [
        Ticket("t01", "notification-api", "clients miss deadlines waiting on the renderer; check rendertail-p95", "rb-notification", "Dependency timeout after rollout"),
        Ticket("t02", "events-worker", "partition requeueing partner failures; retrycascade-hotpart", "rb-events", "Consumer retry storm"),
        Ticket("t03", "search-index", "indexer stuck after pressure; indexstarve-segcheck", "rb-search", "Index worker starvation"),
        Ticket("t04", "auth-gateway", "tooling identity cannot write incidents; iamdrift-minpriv", "rb-auth", "Permission drift on tool accounts"),
        Ticket("t05", "profile-api", "new build only erroring; canarydelta-buildonly", "rb-profile", "Rollout regression checklist"),
        Ticket("t06", "notification-api", "two desks same outage window; sharedwindow-tscheck", "rb-multi-ticket", "Cross-service timeout correlation"),
        Ticket("t07", "notification-api", "pause traffic until renderer latency attached; rendertail-p95", "rb-notification", "Dependency timeout after rollout"),
        Ticket("t08", "events-worker", "retries amplify backlog; retrycascade-hotpart", "rb-events", "Consumer retry storm"),
        Ticket("t09", "search-index", "confirm segments before restart; indexstarve-segcheck", "rb-search", "Index worker starvation"),
        Ticket("t10", "auth-gateway", "restore minimum permission set; iamdrift-minpriv", "rb-auth", "Permission drift on tool accounts"),
        Ticket("t11", "profile-api", "canary worse than baseline; canarydelta-buildonly", "rb-profile", "Rollout regression checklist"),
        Ticket("t12", "notification-api", "check shared outage timestamps; sharedwindow-tscheck", "rb-multi-ticket", "Cross-service timeout correlation"),
    ]
    return docs, tickets


def _lexical_rank(query: str, docs: list[Doc], service: str | None) -> list[Doc]:
    q = set(_tokens(query))
    scored = []
    for doc in docs:
        if service and doc.service != service:
            continue
        score = len(q & set(_tokens(doc.title + " " + doc.body)))
        scored.append((score, doc.id, doc))
    scored.sort(key=lambda row: (-row[0], row[1]))
    return [row[2] for row in scored]


def _a0_rrf(query: str, docs: list[Doc], service: str | None, limit: int) -> list[Doc]:
    candidates = [doc for doc in docs if service is None or doc.service == service]
    if not candidates:
        return []
    q = set(_tokens(query))
    lexical = sorted(
        candidates,
        key=lambda doc: (len(q & set(_tokens(doc.title + " " + doc.body))), doc.id),
        reverse=True,
    )
    corpus = [doc.title + " " + doc.body for doc in candidates]
    provider = _TfidfFallback(corpus)
    qv = provider.embed(query)
    semantic = sorted(
        candidates,
        key=lambda doc: (
            _cosine(qv, provider.embed(doc.title + " " + doc.body)),
            doc.id,
        ),
        reverse=True,
    )
    fused = rrf_fuse([[doc.id for doc in lexical], [doc.id for doc in semantic]])
    by_id = {doc.id: doc for doc in candidates}
    return [by_id[doc_id] for doc_id, _ in fused[:limit]]


def _metrics(hits: list[bool], reciprocal_ranks: list[float], latencies_ms: list[float]) -> dict[str, float]:
    n = len(hits) or 1
    return {
        "recall_at_5": sum(hits) / n,
        "mrr": sum(reciprocal_ranks) / n,
        "p50_ms": statistics.median(latencies_ms) if latencies_ms else 0.0,
        "p95_ms": (
            statistics.quantiles(latencies_ms, n=20)[18]
            if len(latencies_ms) >= 20
            else (sorted(latencies_ms)[max(0, math.ceil(0.95 * len(latencies_ms)) - 1)] if latencies_ms else 0.0)
        ),
    }


def evaluate() -> dict[str, object]:
    docs, tickets = build_corpus()
    chunked = ChunkedHybridRetriever(
        [{"id": d.id, "service": d.service, "title": d.title, "body": d.body} for d in docs],
        reranker=LexicalOverlapReranker(),
        max_chars=900,
    )
    chunked_only = ChunkedHybridRetriever(
        [{"id": d.id, "service": d.service, "title": d.title, "body": d.body} for d in docs],
        reranker=None,
        max_chars=900,
    )

    arms: dict[str, dict[str, object]] = {}
    for arm_name, searcher in (
        ("lexical", lambda ticket, k: _lexical_rank(ticket.text, docs, ticket.service)[:k]),
        ("a0_rrf", lambda ticket, k: _a0_rrf(ticket.text, docs, ticket.service, k)),
        (
            "chunk_rrf",
            lambda ticket, k: chunked_only.search(ticket.text, ticket.service, k),
        ),
        (
            "chunk_rrf_rerank",
            lambda ticket, k: chunked.search(ticket.text, ticket.service, k),
        ),
    ):
        hits: list[bool] = []
        ranks: list[float] = []
        latencies: list[float] = []
        for ticket in tickets:
            started = time.perf_counter()
            results = searcher(ticket, 5)
            latencies.append((time.perf_counter() - started) * 1000)
            ids = []
            headings = []
            for item in results:
                if isinstance(item, Doc):
                    ids.append(item.id)
                    headings.append(item.relevant_heading)
                else:
                    ids.append(str(item.get("parent_id") or item.get("id")))
                    headings.append(str(item.get("heading") or ""))
            hit = ticket.expected_doc in ids
            hits.append(hit)
            rr = 0.0
            for index, doc_id in enumerate(ids, start=1):
                if doc_id == ticket.expected_doc:
                    # Prefer the chunk whose heading matches when present.
                    if not headings[index - 1] or ticket.expected_heading.lower() in headings[index - 1].lower():
                        rr = 1.0 / index
                        break
                    if rr == 0.0:
                        rr = 1.0 / index
            ranks.append(rr)
        arms[arm_name] = _metrics(hits, ranks, latencies)

    payload = {
        "corpus": {"documents": len(docs), "tickets": len(tickets), "chunk_count": len(chunked.chunks)},
        "arms": arms,
        "notes": [
            "Default G-01 path remains whole-document A0-RRF without chunking or rerank.",
            "chunk_rrf_rerank uses Markdown slices + RRF + LexicalOverlapReranker (offline).",
            "Cross-encoder/API rerankers are opt-in via CrossEncoderReranker and are not required here.",
        ],
    }
    return payload


def render_md(payload: dict[str, object]) -> str:
    arms = payload["arms"]  # type: ignore[index]
    lines = [
        "# Chunk + Rerank ablation results",
        "",
        f"Corpus: {payload['corpus']['documents']} long Markdown runbooks, "
        f"{payload['corpus']['tickets']} tickets, "
        f"{payload['corpus']['chunk_count']} chunks after structural slice.",
        "",
        "| method | Recall@5 | MRR | p50 ms | p95 ms |",
        "|---|---:|---:|---:|---:|",
    ]
    for name in ("lexical", "a0_rrf", "chunk_rrf", "chunk_rrf_rerank"):
        row = arms[name]
        lines.append(
            f"| {name} | {row['recall_at_5']:.4f} | {row['mrr']:.4f} | "
            f"{row['p50_ms']:.4f} | {row['p95_ms']:.4f} |"
        )
    lines.extend(
        [
            "",
            "## Latency–quality trade-off",
            "",
            "- `lexical` is cheapest and is the control baseline.",
            "- `a0_rrf` is the G-01-shaped whole-document hybrid (TF-IDF fallback, offline).",
            "- `chunk_rrf` alone can **lose** Recall@5 versus whole-document arms on this "
            "adversarial shared-vocabulary corpus (slices without a second stage).",
            "- `chunk_rrf_rerank` recovers Recall/MRR but pays roughly an order of magnitude "
            "more p50/p95 than `lexical`; it does **not** beat `a0_rrf` on quality here.",
            "- Therefore this arm stays opt-in experimental evidence, not a G-01 replacement.",
            "",
            "## Reproduce",
            "",
            "```powershell",
            "python experiments/rag/chunk_rerank_ablation.py",
            "```",
            "",
        ]
    )
    for note in payload.get("notes", []):  # type: ignore[union-attr]
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    payload = evaluate()
    OUT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_md(payload), encoding="utf-8")
    print(OUT_MD.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
