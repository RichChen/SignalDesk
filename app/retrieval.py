from __future__ import annotations

import re
from typing import Any


def _tokens(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9_-]+", text.lower()) if len(token) > 2}


class RunbookRetriever:
    def __init__(self, db):
        self.db = db

    def search(self, query: str, service: str, limit: int = 3) -> list[dict[str, Any]]:
        query_tokens = _tokens(query)
        scored = []
        for book in self.db.list_runbooks():
            corpus = " ".join([book["title"], book["service"], book["body"], " ".join(book["tags"])])
            score = len(query_tokens & _tokens(corpus))
            if book["service"] == service:
                score += 2
            scored.append((score, book))
        return [book for score, book in sorted(scored, key=lambda pair: pair[0], reverse=True)[:limit] if score > 0]

