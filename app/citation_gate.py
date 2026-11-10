from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


ACTIVE_STATUSES = {"active", "current", "verified", "approved"}
REJECTED_STATUSES = {"superseded", "tombstone", "deleted", "revoked", "inactive"}


@dataclass(frozen=True)
class CitationSource:
    """Typed source metadata used by the deterministic citation gate."""

    source_id: str
    source_type: str
    version: str = "current"
    status: str = "active"


def sources_from_evidence(observations: Iterable[Any], runbooks: Iterable[dict[str, Any]]) -> list[CitationSource]:
    """Build a source catalog from the current investigation inputs.

    Observation names (``metrics``, ``logs`` and so on) are valid source IDs,
    but remain typed as observations. Runbook metadata is preserved so a stale
    document cannot be revived by a model citation.
    """

    sources: list[CitationSource] = []
    seen: set[str] = set()
    for observation in observations:
        source_id = getattr(observation, "source", None)
        source_type = "observation"
        if isinstance(observation, dict):
            source_id = observation.get("source", source_id)
            # Memory rows carry their own type so a diagnosis citing approved memory is
            # distinguishable from one citing a connector observation. Without this the
            # review UI could not tell a memory from telemetry.
            source_type = str(observation.get("source_type") or "observation")
        if source_id and str(source_id) not in seen:
            sources.append(CitationSource(source_id=str(source_id), source_type=source_type))
            seen.add(str(source_id))
    for book in runbooks:
        source_id = str(book.get("id", ""))
        if not source_id or source_id in seen:
            continue
        sources.append(
            CitationSource(
                source_id=source_id,
                source_type=str(book.get("source_type", "runbook")),
                version=str(book.get("version", "current")),
                status=str(book.get("status", "active")).lower(),
            )
        )
        seen.add(source_id)
    return sources


def validate_citations(citations: Iterable[str], sources: Iterable[CitationSource]) -> dict[str, Any]:
    """Accept only citations present in the typed, current source catalog.

    The gate is deliberately deterministic. It does not decide whether a
    sentence is entailed by a source; it only prevents unknown and superseded
    source IDs from entering the approved citation list. Claim-to-span
    entailment remains a separate evaluator concern.
    """

    catalog = {source.source_id: source for source in sources}
    accepted: list[str] = []
    rejected: list[dict[str, str]] = []
    for raw in citations:
        source_id = str(raw)
        source = catalog.get(source_id)
        if source is None:
            rejected.append({"source_id": source_id, "reason": "unknown_source"})
            continue
        if source.status in REJECTED_STATUSES:
            rejected.append({"source_id": source_id, "reason": f"status_{source.status}"})
            continue
        if source.status not in ACTIVE_STATUSES:
            rejected.append({"source_id": source_id, "reason": f"status_not_active:{source.status}"})
            continue
        if source_id not in accepted:
            accepted.append(source_id)
    return {
        "accepted": accepted,
        "rejected": rejected,
        "accepted_by_type": {
            source_type: [source_id for source_id in accepted if catalog[source_id].source_type == source_type]
            for source_type in sorted({catalog[source_id].source_type for source_id in accepted})
        },
    }
