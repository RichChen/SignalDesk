"""Opt-in check for RCAEval service percentiles, used by both replay and evaluation."""
from collections.abc import Iterable, Mapping
import math
from typing import Literal


def _measurement(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def needs_outcome_check(service: str, metric: str, reference: float, observed: float) -> bool:
    """The caller has a supported leading candidate from the original ranking rule."""
    return (
        bool(service)
        and metric in (f"{service}_latency-50", f"{service}_latency-90")
        and _measurement(reference) and _measurement(observed)
        and observed < reference
    )


def review_decision(
    service: str, metric: str, reference: float, observed: float,
    readings: Iterable[Mapping],
) -> Literal["not_applicable", "abstain", "retain"]:
    """Review a supported rank using one same-window query with sufficient sample coverage.

    A rising error measure for this service corroborates impact. The caller may retain
    its original candidate; this check cannot nominate another service or approve an action.
    """
    if not needs_outcome_check(service, metric, reference, observed):
        return "not_applicable"
    errors = [row for row in readings if row.get("service") == service and row.get("metric") == f"{service}_error"]
    if len(errors) == 1:
        before, after = errors[0].get("reference"), errors[0].get("observed")
        if _measurement(before) and _measurement(after) and after > before:
            return "retain"
    return "abstain"
