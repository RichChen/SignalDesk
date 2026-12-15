from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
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


class Reranker(Protocol):
    """Optional second-stage ranker. Default path keeps ``reranker=None`` (G-01 unchanged)."""

    name: str

    def rerank(
        self,
        query: str,
        candidates: Sequence[dict[str, Any]],
        *,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class MarkdownChunk:
    """One structurally sliced unit from a Markdown document."""

    id: str
    parent_id: str
    heading: str
    text: str
    level: int
    order: int

    @property
    def corpus(self) -> str:
        return " ".join(part for part in (self.heading, self.text) if part).strip()


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def chunk_markdown(
    text: str,
    *,
    parent_id: str = "doc",
    max_chars: int = 1200,
) -> list[MarkdownChunk]:
    """Split Markdown on ATX headings, then pack oversized sections.

    Empty documents yield one empty chunk so callers can keep a stable parent id.
    This helper is available to experiments and opt-in retrievers; the default
    ``A0RRFKnowledgeRetriever.search`` path does not call it.
    """

    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    sections: list[tuple[str, int, list[str]]] = [("", 0, [])]
    for line in lines:
        match = _HEADING_RE.match(line)
        if match:
            sections.append((match.group(2).strip(), len(match.group(1)), []))
            continue
        sections[-1][2].append(line)
    # Drop a leading empty preamble only when later headings exist and it has no body.
    if len(sections) > 1 and not sections[0][0] and not "".join(sections[0][2]).strip():
        sections = sections[1:]

    chunks: list[MarkdownChunk] = []
    order = 0
    for heading, level, body_lines in sections:
        body = "\n".join(body_lines).strip()
        pieces = _pack_text(body, max_chars=max_chars) or [""]
        for piece_index, piece in enumerate(pieces):
            chunk_heading = heading if piece_index == 0 else f"{heading} (cont. {piece_index + 1})"
            chunk_text = piece if piece else (heading if not body else "")
            if not chunk_heading and not chunk_text:
                continue
            chunks.append(
                MarkdownChunk(
                    id=f"{parent_id}#c{order:03d}",
                    parent_id=parent_id,
                    heading=chunk_heading,
                    text=chunk_text or chunk_heading,
                    level=level,
                    order=order,
                )
            )
            order += 1
    if not chunks:
        chunks.append(
            MarkdownChunk(id=f"{parent_id}#c000", parent_id=parent_id, heading="", text="", level=0, order=0)
        )
    return chunks


def _pack_text(text: str, *, max_chars: int) -> list[str]:
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if not paragraphs:
        return [text[i : i + max_chars] for i in range(0, len(text), max_chars)]
    packed: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if not current:
            current = paragraph
            continue
        candidate = f"{current}\n\n{paragraph}"
        if len(candidate) <= max_chars:
            current = candidate
        else:
            packed.append(current)
            current = paragraph
    if current:
        packed.append(current)
    # Hard-split any remaining oversized paragraph.
    final: list[str] = []
    for block in packed:
        if len(block) <= max_chars:
            final.append(block)
        else:
            final.extend(block[i : i + max_chars] for i in range(0, len(block), max_chars))
    return final


class LexicalOverlapReranker:
    """Deterministic offline reranker: token overlap on title/body/snippet fields."""

    name = "lexical-overlap"

    def __init__(self, *, title_weight: float = 2.0, body_weight: float = 1.0):
        self.title_weight = title_weight
        self.body_weight = body_weight

    def rerank(
        self,
        query: str,
        candidates: Sequence[dict[str, Any]],
        *,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        query_tokens = set(_tokens(query))
        scored: list[tuple[float, int, dict[str, Any]]] = []
        for index, item in enumerate(candidates):
            title = " ".join(
                str(item.get(key) or "")
                for key in ("title", "heading", "id")
            )
            body = " ".join(
                str(item.get(key) or "")
                for key in ("body", "text", "snippet", "detail", "corpus")
            )
            title_hit = len(query_tokens & set(_tokens(title)))
            body_hit = len(query_tokens & set(_tokens(body)))
            base = float(item.get("score") or 0.0)
            score = base + self.title_weight * title_hit + self.body_weight * body_hit
            enriched = {
                **item,
                "score": round(score, 6),
                "rerank": {
                    "method": self.name,
                    "title_overlap": title_hit,
                    "body_overlap": body_hit,
                    "prior_score": base,
                },
            }
            scored.append((score, index, enriched))
        scored.sort(key=lambda row: (-row[0], row[1]))
        ordered = [row[2] for row in scored]
        return ordered if top_k is None else ordered[:top_k]


class CrossEncoderReranker:
    """Optional neural reranker; importing the class never downloads a model."""

    name = "cross-encoder"

    def __init__(self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"):
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise RuntimeError("Install the 'embeddings' extra to use CrossEncoderReranker") from exc
        self.model_name = model_name
        self._model = CrossEncoder(model_name)

    def rerank(
        self,
        query: str,
        candidates: Sequence[dict[str, Any]],
        *,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        pairs = []
        for item in candidates:
            text = " ".join(
                str(item.get(key) or "")
                for key in ("title", "heading", "body", "text", "snippet", "corpus")
            )
            pairs.append([query, text])
        if not pairs:
            return []
        scores = [float(value) for value in self._model.predict(pairs)]
        ranked = sorted(
            (
                {
                    **item,
                    "score": round(score, 6),
                    "rerank": {"method": self.name, "model": self.model_name, "prior_score": item.get("score")},
                },
                index,
                score,
            )
            for index, (item, score) in enumerate(zip(candidates, scores))
        )
        ranked.sort(key=lambda row: (-row[2], row[1]))
        ordered = [row[0] for row in ranked]
        return ordered if top_k is None else ordered[:top_k]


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

    ``reranker`` defaults to ``None`` so G-01 behaviour is unchanged. When set, the
    fused shortlist is expanded then re-ordered by the injected reranker.
    """

    def __init__(
        self,
        db,
        embedding_provider: EmbeddingProvider | None = None,
        reranker: Reranker | None = None,
        *,
        rerank_pool: int = 12,
    ):
        self.db = db
        self.embedding_provider = embedding_provider
        self.reranker = reranker
        self.rerank_pool = max(1, int(rerank_pool))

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
        pool = limit if self.reranker is None else max(limit, self.rerank_pool)
        result = []
        for score, book in fused[:pool]:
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
        if self.reranker is None:
            return result[:limit]
        reranked = self.reranker.rerank(query, result, top_k=limit)
        for item in reranked:
            item["retrieval_method"] = f"rrf/{provider.name}+{self.reranker.name}"
        return reranked


def rrf_fuse(
    ranked_lists: Sequence[Sequence[str]],
    *,
    rrf_k: int = 60,
) -> list[tuple[str, float]]:
    """Reciprocal-rank fusion over id lists. Exposed for chunked / ablation experiments."""

    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, item_id in enumerate(ranked, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (rrf_k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


class ChunkedHybridRetriever:
    """Opt-in retriever over Markdown chunks. Not wired into the default HTTP path."""

    def __init__(
        self,
        documents: Sequence[dict[str, Any]],
        *,
        reranker: Reranker | None = None,
        max_chars: int = 1200,
        embedding_provider: EmbeddingProvider | None = None,
    ):
        self.reranker = reranker
        self.embedding_provider = embedding_provider
        self.chunks: list[dict[str, Any]] = []
        for document in documents:
            parent_id = str(document.get("id") or "doc")
            body = str(document.get("body") or document.get("text") or "")
            for chunk in chunk_markdown(body, parent_id=parent_id, max_chars=max_chars):
                self.chunks.append(
                    {
                        "id": chunk.id,
                        "parent_id": parent_id,
                        "title": document.get("title") or chunk.heading or parent_id,
                        "heading": chunk.heading,
                        "service": document.get("service"),
                        "body": chunk.text,
                        "corpus": chunk.corpus,
                        "version": document.get("version", "current"),
                        "status": document.get("status", "active"),
                        "source_type": document.get("source_type", "runbook"),
                        "tags": list(document.get("tags") or []),
                    }
                )

    def search(self, query: str, service: str | None = None, limit: int = 5) -> list[dict[str, Any]]:
        candidates = [
            chunk
            for chunk in self.chunks
            if service is None or chunk.get("service") in {None, service}
        ]
        if not candidates:
            return []
        query_tokens = set(_tokens(query))
        lexical_scores = {
            chunk["id"]: len(query_tokens & set(_tokens(chunk["corpus"]))) for chunk in candidates
        }
        lexical_ranked = sorted(
            candidates, key=lambda chunk: (lexical_scores[chunk["id"]], chunk["id"]), reverse=True
        )
        documents = [chunk["corpus"] for chunk in candidates]
        provider = self.embedding_provider or _TfidfFallback(documents)
        query_vector = provider.embed(query)
        vectors = [provider.embed(document) for document in documents]
        semantic_scores = {
            chunk["id"]: _cosine(query_vector, vector)
            for chunk, vector in zip(candidates, vectors)
        }
        semantic_ranked = sorted(
            candidates, key=lambda chunk: (semantic_scores[chunk["id"]], chunk["id"]), reverse=True
        )
        fused_ids = rrf_fuse(
            [
                [chunk["id"] for chunk in lexical_ranked],
                [chunk["id"] for chunk in semantic_ranked],
            ]
        )
        by_id = {chunk["id"]: chunk for chunk in candidates}
        pool = limit if self.reranker is None else max(limit, 20)
        result = []
        for chunk_id, score in fused_ids[:pool]:
            chunk = by_id[chunk_id]
            result.append(
                {
                    **chunk,
                    "score": round(score, 6),
                    "retrieval_method": f"chunk-rrf/{provider.name}",
                    "citation": {
                        "source_type": chunk.get("source_type", "runbook"),
                        "source_id": chunk["parent_id"],
                        "chunk_id": chunk_id,
                        "version": chunk.get("version", "current"),
                        "status": chunk.get("status", "active"),
                    },
                }
            )
        if self.reranker is None:
            return result[:limit]
        reranked = self.reranker.rerank(query, result, top_k=limit)
        for item in reranked:
            item["retrieval_method"] = f"chunk-rrf/{provider.name}+{self.reranker.name}"
        return reranked


class RunbookRetriever(A0RRFKnowledgeRetriever):
    """Backward-compatible name used by the investigation engine."""

