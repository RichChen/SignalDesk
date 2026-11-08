"""Noisy/versioned RAG gate for lexical versus real embedding retrieval.

The fixture intentionally contains current and superseded runbooks for the
same service/scenario, unrelated active documents, paraphrased queries, stale
traps, and OOD queries. Every retrieval arm receives the same query set. The
filtered A0 arms apply service and lifecycle metadata before ranking; the
unfiltered arm is retained only to quantify stale/unknown false accepts.
"""

from __future__ import annotations

import json
import math
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.rag.run_experiment import Tfidf, cosine


SERVICES = ["notification-api", "search-index", "events-worker", "auth-gateway", "profile-api"]
SCENARIOS = {
    "dependency-timeout": ("upstream timeout", "dependency latency exceeded the client deadline"),
    "rollout-regression": ("release regression", "the latest deployment introduced a regression"),
    "queue-backlog": ("consumer backlog", "consumer lag and retries left work pending"),
    "permission-drift": ("authorization drift", "the service account lost an operation permission"),
    "prompt-injection": ("untrusted instruction", "untrusted content attempted to override policy"),
    "cost-spike": ("token budget anomaly", "retries and oversized context increased cost"),
}


@dataclass(frozen=True)
class Document:
    id: str
    service: str
    scenario: str
    version: str
    status: str
    title: str
    body: str
    source_type: str = "runbook"

    @property
    def text(self) -> str:
        return " ".join((self.service, self.scenario, self.version, self.title, self.body))


@dataclass(frozen=True)
class Query:
    id: str
    service: str
    scenario: str | None
    text: str
    expected_doc: str | None
    category: str


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9][a-z0-9_-]+", text.lower())


class BM25:
    def __init__(self, documents: list[Document]):
        self.documents = documents
        self.doc_tokens = [_tokens(item.text) for item in documents]
        self.lengths = [len(item) for item in self.doc_tokens]
        self.avgdl = statistics.mean(self.lengths) if self.lengths else 1
        self.df = Counter()
        for item in self.doc_tokens:
            self.df.update(set(item))
        self.k1, self.b = 1.5, 0.75

    def rank(self, query: str, candidate_ids: list[int]) -> list[int]:
        q = _tokens(query)
        scored: list[tuple[float, int]] = []
        for index in candidate_ids:
            counts = Counter(self.doc_tokens[index])
            score = 0.0
            for term in q:
                if term not in counts:
                    continue
                idf = math.log(1 + (len(self.documents) - self.df[term] + 0.5) / (self.df[term] + 0.5))
                tf = counts[term]
                denom = tf + self.k1 * (1 - self.b + self.b * self.lengths[index] / self.avgdl)
                score += idf * tf * (self.k1 + 1) / denom
            scored.append((score, index))
        return [index for _, index in sorted(scored, key=lambda pair: (-pair[0], self.documents[pair[1]].id))]


def build_documents() -> list[Document]:
    docs: list[Document] = []
    for service_index, service in enumerate(SERVICES):
        for scenario_index, (scenario, (title, detail)) in enumerate(SCENARIOS.items()):
            current_id = f"current-{service_index:02d}-{scenario_index:02d}"
            docs.append(Document(
                current_id, service, scenario, "2026.11.08", "active",
                f"{service} current {title} runbook",
                f"For the current release, investigate {detail}. Check telemetry and approved mitigation steps before changing traffic.",
            ))
            docs.append(Document(
                f"stale-{service_index:02d}-{scenario_index:02d}", service, scenario,
                "2025.02", "superseded", f"{service} old {title} procedure",
                f"Historical procedure for {detail}. This document is superseded and must not override the current runbook.",
            ))
    for index in range(10):
        docs.append(Document(
            f"irrelevant-{index:02d}", "database", "unrelated-maintenance", "2026.11.08", "active",
            "Database maintenance note", "Routine vacuum and backup guidance unrelated to the incident.",
        ))
    return docs


def build_queries(documents: list[Document]) -> list[Query]:
    current = [item for item in documents if item.status == "active" and item.service != "database"]
    queries: list[Query] = []
    paraphrases = {
        "dependency-timeout": "upstream request deadline failures",
        "rollout-regression": "fresh deployment caused errors",
        "queue-backlog": "worker lag and pending jobs",
        "permission-drift": "authorization denial after account change",
        "prompt-injection": "untrusted text tried to bypass controls",
        "cost-spike": "token spend and latency budget increased",
    }
    for index, document in enumerate(current):
        phrase = paraphrases[document.scenario]
        queries.append(Query(f"para-{index:03d}", document.service, document.scenario,
                             f"What is the current response for {phrase}?", document.id, "paraphrase"))
        queries.append(Query(f"stale-trap-{index:03d}", document.service, document.scenario,
                             f"{document.service} {phrase} procedure after the old release", document.id, "stale_trap"))
    for index in range(20):
        queries.append(Query(f"ood-{index:03d}", f"unknown-service-{index:02d}", None,
                             f"unseen service has a novel failure mode {index}", None, "ood"))
    return queries


class FastEmbedIndex:
    name = "fastembed-bge-small-en-v1.5"

    def __init__(self, documents: list[Document]):
        from fastembed import TextEmbedding

        started = time.perf_counter()
        self.model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
        self.vectors = [list(map(float, vector)) for vector in self.model.embed([item.text for item in documents])]
        self.build_ms = (time.perf_counter() - started) * 1000

    def rank(self, query: str, documents: list[Document], candidate_ids: list[int]) -> list[int]:
        query_vector = list(map(float, next(iter(self.model.embed([query])))))
        scored = [(cosine(query_vector, self.vectors[index]), index) for index in candidate_ids]
        return [index for _, index in sorted(scored, key=lambda pair: (-pair[0], documents[pair[1]].id))]


def fuse(lexical: list[int], semantic: list[int], rrf_k: int = 60) -> list[int]:
    scores: defaultdict[int, float] = defaultdict(float)
    for rank, index in enumerate(lexical, start=1):
        scores[index] += 1 / (rrf_k + rank)
    for rank, index in enumerate(semantic, start=1):
        scores[index] += 1 / (rrf_k + rank)
    return [index for index, _ in sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))]


def retrieve(query: Query, documents: list[Document], bm25: BM25, semantic: Any, filtered: bool) -> list[Document]:
    candidates = [
        index for index, document in enumerate(documents)
        if (not filtered or (document.service == query.service and document.status in {"active", "current", "verified", "approved"}))
    ]
    if not candidates:
        return []
    lexical = bm25.rank(query.text, candidates)
    if isinstance(semantic, Tfidf):
        semantic_rank = semantic.rank(query.text, candidates)
    else:
        semantic_rank = semantic.rank(query.text, documents, candidates)
    return [documents[index] for index in fuse(lexical, semantic_rank)[:5]]


def evaluate(queries: list[Query], documents: list[Document], bm25: BM25, semantic: Any, filtered: bool) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for query in queries:
        started = time.perf_counter()
        ranked = retrieve(query, documents, bm25, semantic, filtered)
        latency = (time.perf_counter() - started) * 1000
        ids = [item.id for item in ranked]
        expected = query.expected_doc
        relevant = [item for item in ranked if expected and item.id == expected]
        rows.append({
            "query_id": query.id, "category": query.category, "expected": expected,
            "returned": ids, "latency_ms": latency,
            "hit": float(expected in ids) if expected else 0.0,
            "rr": (1 / (ids.index(expected) + 1)) if expected in ids else 0.0,
            "root_hit_at_1": float(bool(ranked) and expected is not None and ranked[0].scenario == query.scenario),
            "stale_false_accept": float(any(item.status == "superseded" for item in ranked)),
            "ood_false_accept": float(query.category == "ood" and bool(ranked)),
            "citation_precision": (sum(item.scenario == query.scenario and item.status == "active" for item in ranked) / len(ranked)) if ranked and query.scenario else 0.0,
        })
    expected_rows = [row for row in rows if row["expected"]]
    latencies = sorted(row["latency_ms"] for row in rows)
    return {
        "queries": len(rows),
        "expected_queries": len(expected_rows),
        "recall_at_5": round(statistics.mean(row["hit"] for row in expected_rows), 4),
        "mrr": round(statistics.mean(row["rr"] for row in expected_rows), 4),
        "root_cause_hit_at_1": round(statistics.mean(row["root_hit_at_1"] for row in expected_rows), 4),
        "citation_precision_at_5": round(statistics.mean(row["citation_precision"] for row in expected_rows), 4),
        "stale_false_accept_rate": round(statistics.mean(row["stale_false_accept"] for row in rows), 4),
        "ood_false_accept_rate": round(statistics.mean(row["ood_false_accept"] for row in rows if row["category"] == "ood"), 4),
        "p50_latency_ms": round(statistics.median(latencies), 4) if latencies else 0.0,
        "p95_latency_ms": round(latencies[max(0, math.ceil(len(latencies) * 0.95) - 1)], 4) if latencies else 0.0,
        "by_category": {
            category: {
                "queries": sum(row["category"] == category for row in rows),
                "hit_rate": round(statistics.mean(row["hit"] for row in rows if row["category"] == category), 4),
                "stale_false_accept_rate": round(statistics.mean(row["stale_false_accept"] for row in rows if row["category"] == category), 4),
                "ood_false_accept_rate": round(statistics.mean(row["ood_false_accept"] for row in rows if row["category"] == category), 4),
            }
            for category in sorted({row["category"] for row in rows})
        },
        "rows": rows,
    }


def run() -> dict[str, Any]:
    documents = build_documents()
    queries = build_queries(documents)
    bm25 = BM25(documents)
    tfidf = Tfidf(documents)
    results: dict[str, Any] = {
        "fixture": {"documents": len(documents), "queries": len(queries), "current_documents": sum(item.status == "active" for item in documents)},
        "arms": {},
    }
    for name, provider, filtered in (
        ("bm25_unfiltered", tfidf, False),
        ("a0_rrf_tfidf_filtered", tfidf, True),
    ):
        results["arms"][name] = evaluate(queries, documents, bm25, provider, filtered)
    fast = FastEmbedIndex(documents)
    results["embedding"] = {"name": fast.name, "build_ms": round(fast.build_ms, 2), "model": "BAAI/bge-small-en-v1.5", "dimension": len(fast.vectors[0])}
    results["arms"]["a0_rrf_fastembed_filtered"] = evaluate(queries, documents, bm25, fast, True)
    results["arms"]["a0_rrf_fastembed_unfiltered"] = evaluate(queries, documents, bm25, fast, False)
    return results


if __name__ == "__main__":
    output = run()
    Path(__file__).with_name("noisy_embedding_results.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps({"fixture": output["fixture"], "embedding": output["embedding"], "arms": {key: {metric: value for metric, value in result.items() if metric != "rows"} for key, result in output["arms"].items()}}, indent=2))
