from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from .citation_gate import ACTIVE_STATUSES, REJECTED_STATUSES, CitationSource


_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in",
    "is", "it", "of", "on", "or", "that", "the", "to", "was", "were", "with",
}


@dataclass(frozen=True)
class GroundingSource:
    """Text span catalog entry used by the deterministic claim evaluator."""

    source_id: str
    text: str
    source_type: str = "runbook"
    version: str = "current"
    status: str = "active"

    def metadata(self) -> CitationSource:
        return CitationSource(self.source_id, self.source_type, self.version, self.status)


@dataclass(frozen=True)
class GroundingClaim:
    claim_id: str
    text: str
    citations: tuple[str, ...]


def _tokenize(text: str) -> list[tuple[str, int, int]]:
    tokens: list[tuple[str, int, int]] = []
    for match in re.finditer(r"[A-Za-z0-9][A-Za-z0-9_-]*", text.lower()):
        token = match.group(0)
        if token not in _STOP_WORDS and len(token) > 2:
            tokens.append((token, match.start(), match.end()))
    return tokens


def _stem(token: str) -> str:
    # Small deterministic normalization for versioned runbooks; no model or
    # language-specific stemming is hidden in the evaluator.
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("s") and not token.endswith("ss") and len(token) > 3:
        return token[:-1]
    return token


def _source_match(claim_text: str, source: GroundingSource) -> dict[str, Any]:
    claim_tokens = _tokenize(claim_text)
    source_tokens = _tokenize(source.text)
    source_index: dict[str, list[tuple[int, int]]] = {}
    for token, start, end in source_tokens:
        source_index.setdefault(_stem(token), []).append((start, end))
    matched_terms: list[str] = []
    spans: list[dict[str, int]] = []
    for token, _, _ in claim_tokens:
        positions = source_index.get(_stem(token), [])
        if positions:
            matched_terms.append(token)
            start, end = positions[0]
            spans.append({"start": start, "end": end})
    total = len(claim_tokens)
    score = len(matched_terms) / total if total else 0.0
    if score >= 0.8:
        status = "supported"
    elif score >= 0.35:
        status = "partial"
    else:
        status = "unsupported"
    return {
        "source_id": source.source_id,
        "source_type": source.source_type,
        "version": source.version,
        "status": status,
        "support_score": round(score, 4),
        "matched_terms": matched_terms,
        "spans": spans,
    }


def ground_claims(
    claims: Iterable[GroundingClaim | dict[str, Any]],
    sources: Iterable[GroundingSource | dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate claims against cited source text and lifecycle metadata.

    The evaluator is intentionally conservative and deterministic. A source
    must first pass the existing type/version gate, then provide lexical
    support for the claim. ``partial`` citations are returned for human review;
    only ``supported`` citations enter ``accepted_citations``.
    """

    normalized_sources: list[GroundingSource] = []
    for source in sources:
        if isinstance(source, GroundingSource):
            normalized_sources.append(source)
        else:
            normalized_sources.append(GroundingSource(
                source_id=str(source["source_id"] if "source_id" in source else source["id"]),
                text=str(source.get("text", source.get("body", ""))),
                source_type=str(source.get("source_type", "runbook")),
                version=str(source.get("version", "current")),
                status=str(source.get("status", "active")).lower(),
            ))
    catalog = {source.source_id: source for source in normalized_sources}
    results: list[dict[str, Any]] = []
    accepted: list[str] = []
    review: list[str] = []
    rejected: list[dict[str, str]] = []

    for raw_claim in claims:
        claim = raw_claim if isinstance(raw_claim, GroundingClaim) else GroundingClaim(
            claim_id=str(raw_claim.get("claim_id", raw_claim.get("id", f"claim-{len(results) + 1}"))),
            text=str(raw_claim.get("text", raw_claim.get("claim", ""))),
            citations=tuple(str(item) for item in raw_claim.get("citations", [])),
        )
        citation_results: list[dict[str, Any]] = []
        for source_id in claim.citations:
            source = catalog.get(source_id)
            if source is None:
                rejected.append({"claim_id": claim.claim_id, "source_id": source_id, "reason": "unknown_source"})
                citation_results.append({"source_id": source_id, "status": "rejected", "reason": "unknown_source"})
                continue
            if source.status in REJECTED_STATUSES:
                reason = f"status_{source.status}"
                rejected.append({"claim_id": claim.claim_id, "source_id": source_id, "reason": reason})
                citation_results.append({"source_id": source_id, "status": "rejected", "reason": reason})
                continue
            if source.status not in ACTIVE_STATUSES:
                reason = f"status_not_active:{source.status}"
                rejected.append({"claim_id": claim.claim_id, "source_id": source_id, "reason": reason})
                citation_results.append({"source_id": source_id, "status": "rejected", "reason": reason})
                continue
            match = _source_match(claim.text, source)
            citation_results.append(match)
            if match["status"] == "supported" and source_id not in accepted:
                accepted.append(source_id)
            elif match["status"] == "partial" and source_id not in review:
                review.append(source_id)

        viable = [item for item in citation_results if item.get("status") in {"supported", "partial"}]
        if any(item.get("status") == "supported" for item in viable):
            claim_status = "supported"
        elif any(item.get("status") == "partial" for item in viable):
            claim_status = "partial"
        else:
            claim_status = "unsupported"
        results.append({
            "claim_id": claim.claim_id,
            "claim": claim.text,
            "status": claim_status,
            "citations": citation_results,
        })

    return {
        "claims": results,
        "accepted_citations": accepted,
        "review_citations": review,
        "rejected_citations": rejected,
        "supported_claims": sum(item["status"] == "supported" for item in results),
        "partial_claims": sum(item["status"] == "partial" for item in results),
        "unsupported_claims": sum(item["status"] == "unsupported" for item in results),
    }
