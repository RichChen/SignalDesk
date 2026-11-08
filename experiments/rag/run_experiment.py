from __future__ import annotations

import json
import math
import re
import statistics
import argparse
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9][a-z0-9_-]+", text.lower())


SERVICES = ["notification-api", "search-index", "events-worker", "auth-gateway", "profile-api"]
SCENARIOS = {
    "dependency-timeout": ("dependency timeout", "upstream dependency latency caused requests to exceed the client timeout"),
    "rollout-regression": ("rollout regression", "the latest release introduced a regression and the previous version is healthy"),
    "queue-backlog": ("queue backlog", "consumer lag and retry accumulation caused work to remain pending"),
    "permission-drift": ("permission drift", "a tool or service account lost the permission required for the operation"),
    "prompt-injection": ("prompt injection", "untrusted content attempted to override policy or reveal protected context"),
    "cost-spike": ("cost spike", "retries and oversized context caused an abnormal token and latency budget increase"),
}

VERSIONS = ["2026.11.01", "2026.11.02", "2026.11.03", "2026.11.04", "2026.11.05"]


@dataclass(frozen=True)
class Document:
    id: str
    service: str
    scenario: str
    version: str
    title: str
    body: str

    @property
    def text(self) -> str:
        return " ".join([self.service, self.scenario, self.version, self.title, self.body])


@dataclass(frozen=True)
class Query:
    id: str
    service: str
    scenario: str
    version: str
    text: str
    expected_doc: str


def build_documents() -> list[Document]:
    docs: list[Document] = []
    for service_index, service in enumerate(SERVICES):
        for scenario_index, (scenario, (title, detail)) in enumerate(SCENARIOS.items()):
            version = VERSIONS[(service_index + scenario_index) % len(VERSIONS)]
            docs.append(Document(
                id=f"doc-{service_index:02d}-{scenario_index:02d}",
                service=service,
                scenario=scenario,
                version=version,
                title=f"{service}: {title} response",
                body=(
                    f"Investigate {detail}. Check the {service} service health, recent deploy {version}, "
                    f"logs for {scenario.replace('-', ' ')}, dependency state, and approved mitigation steps. "
                    f"Record evidence before changing traffic or tool permissions."
                ),
            ))
    return docs


QUERY_TEMPLATES = [
    "Upstream requests miss their deadline after release {version}; what dependency evidence should on-call collect?",
    "Retrieve the operational procedure for this {symptom} signal around build {version}.",
]

QUERY_SYMPTOMS = {
    "dependency-timeout": "upstream wait",
    "rollout-regression": "fresh release regression",
    "queue-backlog": "consumer lag",
    "permission-drift": "authorization denial",
    "prompt-injection": "untrusted instruction",
    "cost-spike": "token budget anomaly",
}


def build_queries(documents: list[Document]) -> list[Query]:
    return [
        Query(
            id=f"q-{index:03d}", service=document.service, scenario=document.scenario, version=document.version,
            text=QUERY_TEMPLATES[index % len(QUERY_TEMPLATES)].format(symptom=QUERY_SYMPTOMS[document.scenario], version=document.version),
            expected_doc=document.id,
        )
        for index, document in enumerate(document for _ in range(2) for document in documents)
    ]


class BM25:
    def __init__(self, documents: list[Document]):
        self.documents = documents
        self.doc_tokens = [tokens(document.text) for document in documents]
        self.lengths = [len(item) for item in self.doc_tokens]
        self.avgdl = statistics.mean(self.lengths)
        self.df = Counter()
        for item in self.doc_tokens:
            self.df.update(set(item))
        self.n = len(documents)
        self.k1 = 1.5
        self.b = 0.75

    def rank(self, query: str, candidates: list[int] | None = None) -> list[int]:
        q = tokens(query)
        candidate_ids = candidates if candidates is not None else list(range(self.n))
        scored: list[tuple[float, int]] = []
        for index in candidate_ids:
            counts = Counter(self.doc_tokens[index])
            score = 0.0
            for term in q:
                if term not in counts:
                    continue
                idf = math.log(1 + (self.n - self.df[term] + 0.5) / (self.df[term] + 0.5))
                tf = counts[term]
                denom = tf + self.k1 * (1 - self.b + self.b * self.lengths[index] / self.avgdl)
                score += idf * (tf * (self.k1 + 1) / denom)
            scored.append((score, index))
        return [index for _, index in sorted(scored, key=lambda item: (-item[0], self.documents[item[1]].id))]


class Tfidf:
    """A deterministic local semantic-ish arm; replace with a real embedding provider later."""

    def __init__(self, documents: list[Document]):
        self.documents = documents
        self.doc_tokens = [tokens(document.text) for document in documents]
        self.df = Counter()
        for item in self.doc_tokens:
            self.df.update(set(item))
        self.n = len(documents)

    def vector(self, item: list[str]) -> dict[str, float]:
        counts = Counter(item)
        return {term: (1 + math.log(count)) * math.log((self.n + 1) / (self.df[term] + 1)) for term, count in counts.items()}

    def cosine(self, left: dict[str, float], right: dict[str, float]) -> float:
        dot = sum(value * right.get(term, 0.0) for term, value in left.items())
        left_norm = math.sqrt(sum(value * value for value in left.values()))
        right_norm = math.sqrt(sum(value * value for value in right.values()))
        return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0

    def rank(self, query: str, candidates: list[int] | None = None) -> list[int]:
        q_vector = self.vector(tokens(query))
        candidate_ids = candidates if candidates is not None else list(range(self.n))
        scored = [(self.cosine(q_vector, self.vector(self.doc_tokens[index])), index) for index in candidate_ids]
        return [index for _, index in sorted(scored, key=lambda item: (-item[0], self.documents[item[1]].id))]

    def metadata(self) -> dict[str, object]:
        return {"name": "tfidf-fallback", "backend": "tfidf", "dimension": len(self.df), "fallback": True, "model": None}


class SentenceTransformerEmbedding:
    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2"):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("Install the embeddings extra before using --embedding sentence-transformers") from exc
        self.model_name = model_name
        self._model = SentenceTransformer(model_name)
        self._dimension = int(self._model.get_sentence_embedding_dimension())

    def vector(self, text: str) -> list[float]:
        return [float(value) for value in self._model.encode(text, normalize_embeddings=True)]

    def rank(self, query: str, documents: list[Document], candidates: list[int] | None = None) -> list[int]:
        candidate_ids = candidates if candidates is not None else list(range(len(documents)))
        query_vector = self.vector(query)
        scored = [(cosine(query_vector, self.vector(documents[index].text)), index) for index in candidate_ids]
        return [index for _, index in sorted(scored, key=lambda item: (-item[0], documents[item[1]].id))]

    def metadata(self) -> dict[str, object]:
        return {"name": "sentence-transformers", "backend": "sentence-transformers", "dimension": self._dimension, "fallback": False, "model": self.model_name}


class FastEmbedEmbedding:
    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5"):
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("Install the embeddings extra before using --embedding fastembed") from exc
        self.model_name = model_name
        self._model = TextEmbedding(model_name=model_name)
        self._dimension = len(next(iter(self._model.embed(["dimension probe"]))))

    def vector(self, text: str) -> list[float]:
        return [float(value) for value in next(iter(self._model.embed([text])))]

    def rank(self, query: str, documents: list[Document], candidates: list[int] | None = None) -> list[int]:
        candidate_ids = candidates if candidates is not None else list(range(len(documents)))
        query_vector = self.vector(query)
        scored = [(cosine(query_vector, self.vector(documents[index].text)), index) for index in candidate_ids]
        return [index for _, index in sorted(scored, key=lambda item: (-item[0], documents[item[1]].id))]

    def metadata(self) -> dict[str, object]:
        return {"name": "fastembed", "backend": "fastembed", "dimension": self._dimension, "fallback": False, "model": self.model_name}


def cosine(left: list[float], right: list[float]) -> float:
    numerator = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    return numerator / (left_norm * right_norm) if left_norm and right_norm else 0.0


class Retriever:
    def __init__(self, documents: list[Document], semantic_provider: object | None = None):
        self.documents = documents
        self.bm25 = BM25(documents)
        self.semantic = semantic_provider or Tfidf(documents)

    def baseline(self, query: Query, k: int = 5) -> list[Document]:
        return [self.documents[index] for index in self.bm25.rank(query.text)[:k]]

    def a0_rrf(self, query: Query, k: int = 5, rrf_k: int = 60) -> list[Document]:
        # A0 uses service metadata as a hard filter, then combines lexical and vector ranks.
        candidates = [index for index, document in enumerate(self.documents) if document.service == query.service]
        lexical = self.bm25.rank(query.text, candidates)
        semantic = self.semantic.rank(query.text, self.documents, candidates) if not isinstance(self.semantic, Tfidf) else self.semantic.rank(query.text, candidates)
        scores: defaultdict[int, float] = defaultdict(float)
        for rank, index in enumerate(lexical):
            scores[index] += 1.0 / (rrf_k + rank + 1)
        for rank, index in enumerate(semantic):
            scores[index] += 1.0 / (rrf_k + rank + 1)
        ranked = [index for index, _ in sorted(scores.items(), key=lambda item: (-item[1], self.documents[item[0]].id))]
        return [self.documents[index] for index in ranked[:k]]


def evaluate(queries: list[Query], retriever: Retriever, method: str) -> dict[str, object]:
    recalls: list[float] = []
    reciprocal_ranks: list[float] = []
    citation_precisions: list[float] = []
    root_hits: list[float] = []
    latencies: list[float] = []
    for query in queries:
        start = time.perf_counter_ns()
        docs = retriever.baseline(query) if method == "bm25" else retriever.a0_rrf(query)
        latencies.append((time.perf_counter_ns() - start) / 1_000_000)
        expected = next(document for document in retriever.documents if document.id == query.expected_doc)
        ids = [document.id for document in docs]
        recalls.append(float(query.expected_doc in ids))
        reciprocal_ranks.append(1.0 / (ids.index(query.expected_doc) + 1) if query.expected_doc in ids else 0.0)
        citation_precisions.append(sum(document.service == expected.service and document.scenario == expected.scenario for document in docs) / len(docs))
        root_hits.append(float(bool(docs and docs[0].scenario == expected.scenario)))
    return {
        "queries": len(queries),
        "recall_at_5": round(statistics.mean(recalls), 4),
        "mrr": round(statistics.mean(reciprocal_ranks), 4),
        "citation_precision_at_5": round(statistics.mean(citation_precisions), 4),
        "root_cause_hit_at_1": round(statistics.mean(root_hits), 4),
        "p50_latency_ms": round(statistics.median(latencies), 4),
        "p95_latency_ms": round(sorted(latencies)[max(0, math.ceil(len(latencies) * 0.95) - 1)], 4),
        "embedding_provider": retriever.semantic.metadata(),
    }


def write_jsonl(path: Path, rows: list[object]) -> None:
    path.write_text("\n".join(json.dumps(asdict(row), ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--embedding", choices=["tfidf", "sentence-transformers", "fastembed"], default="tfidf")
    args = parser.parse_args()
    DATA.mkdir(parents=True, exist_ok=True)
    documents = build_documents()
    queries = build_queries(documents)
    write_jsonl(DATA / "documents.jsonl", documents)
    write_jsonl(DATA / "queries.jsonl", queries)
    provider = None
    if args.embedding == "sentence-transformers":
        provider = SentenceTransformerEmbedding()
    elif args.embedding == "fastembed":
        provider = FastEmbedEmbedding()
    retriever = Retriever(documents, semantic_provider=provider)
    results = {"bm25": evaluate(queries, retriever, "bm25"), "a0_rrf": evaluate(queries, retriever, "a0_rrf")}
    (ROOT / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    markdown = [
        "# RAG experiment results",
        "",
        "Synthetic corpus: 30 documents (5 services × 6 incident scenarios), 60 queries (2 per document).",
        f"Embedding backend: `{args.embedding}`. Optional neural backends download models only when explicitly selected.",
        "",
        "| method | Recall@5 | MRR | citation precision@5 | root-cause hit@1 | p50 ms | p95 ms |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for method, metrics in results.items():
        markdown.append(f"| {method} | {metrics['recall_at_5']:.4f} | {metrics['mrr']:.4f} | {metrics['citation_precision_at_5']:.4f} | {metrics['root_cause_hit_at_1']:.4f} | {metrics['p50_latency_ms']:.4f} | {metrics['p95_latency_ms']:.4f} |")
    markdown += [
        "",
        "## Interpretation",
        "",
        "A0-RRF applies the service metadata filter and fuses BM25 and the local semantic arm with reciprocal rank fusion. This is a routing and evaluation baseline, not evidence that a production embedding model will improve diagnosis. The next gate is to replace the local arm with one real embedding model and rerun the same fixed queries.",
        "",
        "## Reproduce",
        "",
        "```powershell",
        "python experiments/rag/run_experiment.py",
        "```",
    ]
    (ROOT / "RESULTS.md").write_text("\n".join(markdown) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()

