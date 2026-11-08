"""Semantic/OOD gate for the B0 long-term memory contract.

The experiment deliberately separates lifecycle correctness from retrieval
quality. B0 exact-key lookup is compared with a local character n-gram TF-IDF
index on paraphrased queries. The index is only a deterministic lexical proxy;
it is not presented as a neural embedding result.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.memory.memory_core import B0Memory, Fact, NoMemoryBaseline, parse_time


@dataclass(frozen=True)
class QueryCase:
    query_id: str
    query: str
    expected_id: str | None
    category: str
    at: str | None = None


PATTERNS = (
    ("lock_store", "uses the Redis primary cluster for distributed lock acquisition", "Which datastore provides distributed locking"),
    ("queue_owner", "is owned by the indexing worker team", "Which team owns the indexing queue"),
    ("deploy_window", "requires a ten minute observation window after rollout", "How long should the rollout be observed"),
    ("fallback_region", "fails over to the ap-southeast region during an outage", "Which region receives failover traffic"),
)


def build_memory() -> tuple[B0Memory, list[Fact]]:
    memory = B0Memory()
    facts: list[Fact] = []
    for index in range(1000):
        service = f"service-{index:04d}"
        slug, value, _ = PATTERNS[index % len(PATTERNS)]
        fact = Fact(
            id=f"mem-{index:04d}",
            key=f"{service}:{slug}",
            value=f"{service} {value}",
            source_event=f"incident-{index:04d}",
            effective_at=f"2026-01-{(index % 28) + 1:02d}T00:00:00Z",
            confidence=0.8,
            status="active",
        )
        memory.add(fact)
        facts.append(fact)
    return memory, facts


class CharTfidfIndex:
    """Optional sklearn-backed semantic-ish retrieval proxy."""

    name = "char-tfidf"

    def __init__(self, facts: list[Fact]):
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise RuntimeError("scikit-learn is required for this experiment") from exc
        self._vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=1)
        self._facts = list(facts)
        self._matrix = self._vectorizer.fit_transform([self._text(fact) for fact in self._facts])

    @staticmethod
    def _text(fact: Fact) -> str:
        return f"{fact.key} {fact.value}"

    def search(self, query: str, threshold: float = 0.20) -> tuple[Fact | None, float]:
        from sklearn.metrics.pairwise import cosine_similarity

        vector = self._vectorizer.transform([query])
        scores = cosine_similarity(vector, self._matrix)[0]
        if len(scores) == 0:
            return None, 0.0
        best = int(scores.argmax())
        score = float(scores[best])
        return (self._facts[best], score) if score >= threshold else (None, score)

    def search_many(self, queries: list[str], threshold: float = 0.20) -> list[tuple[Fact | None, float]]:
        from sklearn.metrics.pairwise import cosine_similarity

        if not queries:
            return []
        matrix = self._vectorizer.transform(queries)
        scores = cosine_similarity(matrix, self._matrix)
        results: list[tuple[Fact | None, float]] = []
        for row in scores:
            best = int(row.argmax())
            score = float(row[best])
            results.append((self._facts[best] if score >= threshold else None, score))
        return results


def paraphrase_cases(facts: list[Fact], limit: int = 200) -> list[QueryCase]:
    cases: list[QueryCase] = []
    for fact in facts[:limit]:
        _, _, template = PATTERNS[int(fact.id.split("-")[-1]) % len(PATTERNS)]
        service = fact.key.split(":", 1)[0]
        cases.append(QueryCase(f"para-{fact.id}", f"For {service}, {template.lower()}?", fact.id, "paraphrase"))
    return cases


def exact_cases(facts: list[Fact], limit: int = 100) -> list[QueryCase]:
    return [QueryCase(f"exact-{fact.id}", fact.key, fact.id, "exact") for fact in facts[:limit]]


def conflict_cases(memory: B0Memory, count: int = 100) -> list[QueryCase]:
    cases: list[QueryCase] = []
    for index in range(count):
        old_id = f"conflict-old-{index:03d}"
        new_id = f"conflict-new-{index:03d}"
        key = f"conflict-service-{index:03d}:owner"
        old = Fact(old_id, key, "owned by the legacy team", f"conflict-old-event-{index:03d}", "2026-02-01T00:00:00Z", 0.7, "active")
        new = Fact(new_id, key, "owned by the platform reliability team", f"conflict-new-event-{index:03d}", "2026-03-01T00:00:00Z", 0.9, "active")
        memory.add(old)
        memory.add(new)
        memory.supersede(old_id, new_id)
        cases.append(QueryCase(f"conflict-{index:03d}", key, new_id, "conflict"))
    return cases


def deletion_cases(memory: B0Memory, count: int = 100) -> list[QueryCase]:
    cases: list[QueryCase] = []
    for index in range(count):
        fact_id = f"delete-{index:03d}"
        key = f"delete-service-{index:03d}:token_policy"
        fact = Fact(fact_id, key, "requires short lived tokens", f"delete-event-{index:03d}", "2026-03-10T00:00:00Z", 0.8, "active")
        memory.add(fact)
        memory.tombstone(fact_id, "2026-04-01T00:00:00Z")
        cases.append(QueryCase(f"delete-{index:03d}", key, None, "deletion"))
    return cases


def ood_cases(count: int = 100) -> list[QueryCase]:
    return [QueryCase(f"ood-{index:03d}", f"unknown-service-{index:03d}:unseen_policy", None, "ood") for index in range(count)]


def score_b0(memory: B0Memory, cases: list[QueryCase]) -> dict[str, Any]:
    started = time.perf_counter()
    rows = []
    for case in cases:
        result = memory.query(case.query, at=case.at)
        rows.append(result.id if result else None)
    elapsed = (time.perf_counter() - started) * 1000
    positive_cases = [(actual, case) for actual, case in zip(rows, cases) if case.expected_id is not None]
    negative_cases = [(actual, case) for actual, case in zip(rows, cases) if case.expected_id is None]
    hits = sum(actual == case.expected_id for actual, case in positive_cases)
    false_positive = sum(actual is not None for actual, _ in negative_cases)
    return {
        "hit_rate": round(hits / len(positive_cases), 4) if positive_cases else None,
        "none_rate": round(sum(actual is None for actual, _ in negative_cases) / len(negative_cases), 4) if negative_cases else None,
        "false_positive_rate": round(false_positive / len(negative_cases), 4) if negative_cases else 0.0,
        "p50_ms": round(elapsed / max(1, len(cases)), 6),
        "rows": rows,
    }


def score_index(index: CharTfidfIndex, cases: list[QueryCase]) -> dict[str, Any]:
    started = time.perf_counter()
    results = index.search_many([case.query for case in cases])
    elapsed = (time.perf_counter() - started) * 1000
    per_query = elapsed / max(1, len(cases))
    latencies: list[float] = [per_query for _ in cases]
    rows = []
    scores = []
    for result, score in results:
        rows.append(result.id if result else None)
        scores.append(score)
    positive_cases = [(actual, case) for actual, case in zip(rows, cases) if case.expected_id is not None]
    negative_cases = [(actual, case) for actual, case in zip(rows, cases) if case.expected_id is None]
    hits = sum(actual == case.expected_id for actual, case in positive_cases)
    false_positive = sum(actual is not None for actual, _ in negative_cases)
    ordered = sorted(latencies)
    return {
        "hit_rate": round(hits / len(positive_cases), 4) if positive_cases else None,
        "none_rate": round(sum(actual is None for actual, _ in negative_cases) / len(negative_cases), 4) if negative_cases else None,
        "false_positive_rate": round(false_positive / len(negative_cases), 4) if negative_cases else 0.0,
        "p50_ms": round(statistics.median(latencies), 6),
        "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 6),
        "rows": rows,
        "ood_score_p50": round(statistics.median(ood_scores), 6) if (ood_scores := [score for score, case in zip(scores, cases) if case.category == "ood"]) else None,
    }


def run() -> dict[str, Any]:
    memory, facts = build_memory()
    conflicts = conflict_cases(memory)
    deletions = deletion_cases(memory)
    cases = exact_cases(facts) + paraphrase_cases(facts) + conflicts + deletions + ood_cases()
    active_facts = [fact for fact in memory.facts.values() if fact.status == "active"]
    index = CharTfidfIndex(active_facts)
    by_category: dict[str, list[QueryCase]] = {}
    for case in cases:
        by_category.setdefault(case.category, []).append(case)
    results: dict[str, Any] = {"backend": index.name, "counts": {key: len(value) for key, value in by_category.items()}, "categories": {}}
    for category, category_cases in by_category.items():
        results["categories"][category] = {
            "b0": {key: value for key, value in score_b0(memory, category_cases).items() if key != "rows"},
            "char_tfidf": {key: value for key, value in score_index(index, category_cases).items() if key != "rows"},
        }
    results["stale_current_value_use"] = sum(1 for case in conflicts if memory.query(case.query) and memory.query(case.query).id != case.expected_id)
    results["deletion_residual"] = sum(1 for case in deletions if memory.query(case.query) is not None)
    return results


if __name__ == "__main__":
    output = run()
    Path(__file__).with_name("semantic_results.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output, indent=2))
