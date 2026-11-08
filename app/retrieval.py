from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Protocol, Sequence


def _tokens(text: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9_-]+", text.lower()) if len(token) > 2]


class EmbeddingProvider(Protocol):
    """Replaceable semantic backend; the default stays dependency-free."""

    name: str

    def embed(self, text: str) -> Sequence[float]: ...

    def metadata(self) -> dict[str, Any]: ...


class KnowledgeRetriever(Protocol):
    def search(self, query: str, service: str | None = None, limit: int = 3) -> list[dict[str, Any]]: ...


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    numerator = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    return numerator / (left_norm * right_norm) if left_norm and right_norm else 0.0


class _TfidfFallback:
    name = "tfidf-fallback"

    def __init__(self, documents: list[str]):
        self.vocabulary = sorted({token for document in documents for token in _tokens(document)})
        document_frequency = Counter()
        for document in documents:
            document_frequency.update(set(_tokens(document)))
        self.idf = {token: math.log((1 + len(documents)) / (1 + document_frequency[token])) + 1 for token in self.vocabulary}

    def embed(self, text: str) -> list[float]:
        counts = Counter(_tokens(text))
        return [counts[token] * self.idf[token] for token in self.vocabulary]

    def metadata(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "backend": "tfidf",
            "dimension": len(self.vocabulary),
            "fallback": True,
            "model": None,
        }


class SentenceTransformerProvider:
    """Optional local provider; importing this class never downloads a model."""

    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2", device: str | None = None):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("Install the 'embeddings' extra to use SentenceTransformerProvider") from exc
        self.name = "sentence-transformers"
        self.model_name = model_name
        self._model = SentenceTransformer(model_name, device=device)
        self._dimension = int(self._model.get_sentence_embedding_dimension())

    def embed(self, text: str) -> list[float]:
        vector = self._model.encode(text, normalize_embeddings=True)
        return [float(value) for value in vector]

    def metadata(self) -> dict[str, Any]:
        return {"name": self.name, "backend": "sentence-transformers", "dimension": self._dimension, "fallback": False, "model": self.model_name}


class FastEmbedProvider:
    """Optional fastembed provider; model download happens only on explicit construction."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5"):
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("Install the 'embeddings' extra to use FastEmbedProvider") from exc
        self.name = "fastembed"
        self.model_name = model_name
        self._model = TextEmbedding(model_name=model_name)
        first = next(iter(self._model.embed(["dimension probe"])))
        self._dimension = len(first)

    def embed(self, text: str) -> list[float]:
        vector = next(iter(self._model.embed([text])))
        return [float(value) for value in vector]

    def metadata(self) -> dict[str, Any]:
        return {"name": self.name, "backend": "fastembed", "dimension": self._dimension, "fallback": False, "model": self.model_name}


class A0RRFKnowledgeRetriever:
    """Hybrid lexical + replaceable semantic retrieval with reciprocal-rank fusion.

    The default semantic arm is a deterministic TF-IDF fallback so the app remains
    runnable offline. A real embedding provider can be injected without changing
    the result contract or citation fields.
    """

    def __init__(self, db, embedding_provider: EmbeddingProvider | None = None):
        self.db = db
        self.embedding_provider = embedding_provider

    def _candidate_books(self, service: str | None) -> list[dict[str, Any]]:
        books = self.db.list_runbooks()
        if service:
            matching = [book for book in books if book["service"] == service]
            if matching:
                return matching
        return books

    @staticmethod
    def _corpus(book: dict[str, Any]) -> str:
        return " ".join([book["title"], book["service"], book["body"], " ".join(book["tags"])])

    def search(self, query: str, service: str | None = None, limit: int = 3) -> list[dict[str, Any]]:
        books = self._candidate_books(service)
        if not books:
            return []
        query_tokens = set(_tokens(query))
        lexical_scores = {book["id"]: len(query_tokens & set(_tokens(self._corpus(book)))) for book in books}
        lexical_ranked = sorted(books, key=lambda book: (lexical_scores[book["id"]], book["id"]), reverse=True)
        documents = [self._corpus(book) for book in books]
        provider = self.embedding_provider or _TfidfFallback(documents)
        query_vector = provider.embed(query)
        vectors = [provider.embed(document) for document in documents]
        provider_metadata = provider.metadata() if hasattr(provider, "metadata") else {"name": getattr(provider, "name", provider.__class__.__name__), "backend": "custom", "dimension": len(query_vector), "fallback": False, "model": None}
        semantic_scores = {book["id"]: _cosine(query_vector, vector) for book, vector in zip(books, vectors)}
        semantic_ranked = sorted(books, key=lambda book: (semantic_scores[book["id"]], book["id"]), reverse=True)

        lexical_position = {book["id"]: position for position, book in enumerate(lexical_ranked, start=1)}
        semantic_position = {book["id"]: position for position, book in enumerate(semantic_ranked, start=1)}
        fused = []
        for book in books:
            book_id = book["id"]
            rrf_score = 1 / (60 + lexical_position[book_id]) + 1 / (60 + semantic_position[book_id])
            fused.append((rrf_score, book))
        fused.sort(key=lambda pair: (pair[0], pair[1]["id"]), reverse=True)
        result = []
        for score, book in fused[:limit]:
            item = {
                **book,
                "score": round(score, 6),
                "retrieval_method": f"rrf/{provider.name}",
                "citation": {
                    "source_type": book.get("source_type", "runbook"),
                    "source_id": book["id"],
                    "version": book.get("version", "current"),
                    "status": book.get("status", "active"),
                },
                "signals": {
                    "lexical_rank": lexical_position[book["id"]],
                    "semantic_rank": semantic_position[book["id"]],
                    "lexical_score": lexical_scores[book["id"]],
                    "semantic_score": round(semantic_scores[book["id"]], 6),
                },
                "embedding_provider": provider_metadata,
            }
            result.append(item)
        return result


class RunbookRetriever(A0RRFKnowledgeRetriever):
    """Backward-compatible name used by the investigation engine."""

