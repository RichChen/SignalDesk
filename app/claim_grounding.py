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
    # Optional evidence validity window (ISO-8601 dates). Empty means the source
    # carries no window; the hardened gate only reads these fields.
    valid_from: str | None = None
    valid_to: str | None = None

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


# ===========================================================================
# Hardened deterministic claim grounding (research path)
# ===========================================================================
#
# ``ground_claims`` above is intentionally frozen: it is the lexical baseline
# used by the adversarial harness, so its output must stay reproducible.
# ``ground_claims_hardened`` is an additive gate with the same inputs and the
# same top-level result shape. It adds unit normalization, numeric range
# reasoning, scope checks, negation parity, time-window containment,
# Chinese/English normalization and cross-source composition. Every citation
# verdict carries a stable snake_case ``reason`` code so an auditor can tell
# *why* a claim was accepted, reviewed or rejected.
#
# Everything below is pure Python with no model call, no network access and no
# randomness, so repeated calls on the same input return identical output.

_NUM = r"\d+(?:\.\d+)?"
_UNIT_PATTERN = (
    r"(milliseconds?|ms|seconds?|secs?|s|minutes?|mins?|min|hours?|hrs?|hr|h"
    r"|[kmgt]b|percent|pct|%)"
)
_QUANTITY_RE = re.compile(rf"(?<![a-z0-9_.])({_NUM})\s*{_UNIT_PATTERN}(?![a-z0-9])")
_CLOCK_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_WINDOW_RE = re.compile(r"(\d{1,2}:\d{2})\s*(?:-|to|and|through|until)\s*(\d{1,2}:\d{2})")
_CLAUSE_RE = re.compile(r"[;.,!?，。；！？]|\bbut\b|\bhowever\b")
_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|none|neither|nor|cannot|can't|won't|didn't|doesn't"
    r"|don't|isn't|wasn't|weren't|without|absent)\b"
)
_UNIVERSAL_RE = re.compile(r"\b(?:all|every|any|everything|entire|whole)\b")
_RESTRICTIVE_RE = re.compile(r"\b(?:only|just|solely|exclusively)\b")
_HARD_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")
_SERVICE_RE = re.compile(r"service-\d+")
_ZH_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")

# Canonical unit label, family and factor to the family base unit
# (seconds for time, megabytes for data, percent for ratios).
_UNIT_ALIASES: dict[str, tuple[str, float, str]] = {
    "ms": ("time", 0.001, "ms"),
    "millisecond": ("time", 0.001, "ms"),
    "milliseconds": ("time", 0.001, "ms"),
    "s": ("time", 1.0, "s"),
    "sec": ("time", 1.0, "s"),
    "secs": ("time", 1.0, "s"),
    "second": ("time", 1.0, "s"),
    "seconds": ("time", 1.0, "s"),
    "min": ("time", 60.0, "min"),
    "mins": ("time", 60.0, "min"),
    "minute": ("time", 60.0, "min"),
    "minutes": ("time", 60.0, "min"),
    "h": ("time", 3600.0, "h"),
    "hr": ("time", 3600.0, "h"),
    "hrs": ("time", 3600.0, "h"),
    "hour": ("time", 3600.0, "h"),
    "hours": ("time", 3600.0, "h"),
    "kb": ("data", 0.001, "KB"),
    "mb": ("data", 1.0, "MB"),
    "gb": ("data", 1000.0, "GB"),
    "tb": ("data", 1000000.0, "TB"),
    "%": ("ratio", 1.0, "%"),
    "pct": ("ratio", 1.0, "%"),
    "percent": ("ratio", 1.0, "%"),
}

# Chinese terms are mapped to their English baseline before tokenization. The
# table is deliberately small and explicit; it is not a translation model.
_ZH_TERMS: tuple[tuple[str, str], ...] = tuple(sorted((
    ("缓存命中率", " cache hit ratio "),
    ("命中率", " hit ratio "),
    ("缓存", " cache "),
    ("错误率", " error rate "),
    ("错误", " error "),
    ("延迟", " latency "),
    ("响应", " response "),
    ("超时", " timeout "),
    ("重试", " retry "),
    ("回滚", " rollback "),
    ("部署", " deploy "),
    ("发布", " release "),
    ("数据库", " database "),
    ("饱和", " saturation "),
    ("请求", " request "),
    ("服务", " service "),
    ("增加", " increase "),
    ("上升", " increase "),
    ("下降", " drop "),
    ("减少", " decrease "),
    ("全部", " all "),
    ("所有", " all "),
    ("每个", " every "),
    ("任何", " any "),
    ("仅仅", " only "),
    ("仅", " only "),
    ("只", " only "),
    ("没有", " not "),
    ("未", " not "),
    ("不", " not "),
    ("无", " not "),
    ("毫秒", " ms "),
    ("分钟", " min "),
    ("秒", " s "),
    ("小时", " hour "),
    ("倍", " times "),
), key=lambda item: -len(item[0])))

_ZH_NUMERALS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
                "六": 6, "七": 7, "八": 8, "九": 9}
_ZH_DIGITS = "零一二两三四五六七八九十百千"
_ZH_UNIT_TERMS = {"毫秒": "ms", "秒": "s", "分钟": "min", "小时": "hour", "倍": "times"}

_HARD_SYNONYMS = {
    "increased": "increase", "increases": "increase", "increasing": "increase",
    "dropped": "drop", "drops": "drop", "dropping": "drop",
    "deployed": "deploy", "deploys": "deploy", "deployment": "deploy",
    "failed": "fail", "fails": "fail", "failing": "fail",
    "affected": "affect", "affects": "affect",
    "timeouts": "timeout", "timed": "time",
    "retries": "retry", "retried": "retry",
    "rose": "rise", "rises": "rise",
    "misses": "miss", "missed": "miss",
}

# Function words, range markers, negation markers and scope markers are not
# evidence terms; they are checked structurally instead of lexically.
_HARD_FILLER = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "before",
    "after", "by", "during", "for", "from", "had", "has", "have", "in", "into",
    "is", "it", "its", "of", "on", "or", "that", "the", "then", "there",
    "these", "this", "those", "to", "was", "were", "when", "where", "which",
    "while", "with", "within", "would", "could", "should", "also", "still",
    "very", "more", "most", "less", "least", "than", "between", "about",
    "not", "no", "never", "none", "neither", "nor", "cannot", "without",
    "absent", "did", "does", "do", "done", "happen", "happened", "happens",
    "show", "shows", "shown", "occur", "occurred", "occurring", "per", "cent",
    "all", "every", "any", "everything", "entire", "whole", "only", "just",
    "solely", "exclusively", "above", "below", "under", "over", "greater",
    "exceed", "exceeds", "few", "fewer", "up", "down", "out", "same", "such",
})

_SUPPORT_REASON_PRIORITY = (
    "cross_source_composition",
    "time_window_satisfied",
    "range_satisfied",
    "unit_equivalent",
    "numeric_match",
    "bilingual_normalized_match",
    "lexical_support",
)

_CONFLICT_REASONS = frozenset({
    "scope_widened",
    "scope_conflict",
    "polarity_conflict",
    "double_negation_conflict",
    "unit_conflict",
    "unit_family_conflict",
    "numeric_value_conflict",
    "numeric_range_conflict",
    "numeric_unverifiable",
    "outside_time_window",
    "time_window_unverifiable",
})

# "Unverifiable" means the cited source simply lacks the needed anchor; another
# cited source may still carry it, so these codes do not block composition.
_HARD_CONFLICT_REASONS = _CONFLICT_REASONS - {
    "numeric_unverifiable",
    "time_window_unverifiable",
}

_NUMERIC_TOLERANCE = 1e-9


@dataclass(frozen=True)
class _Quantity:
    """A normalized number with its unit family and local evidence context."""

    value: float
    unit: str
    family: str
    context: frozenset[str]
    span: tuple[int, int]


@dataclass(frozen=True)
class _Constraint:
    """A numeric range constraint stated by a claim (``between``/``above``/...)."""

    kind: str
    low: _Quantity | None
    high: _Quantity | None
    spans: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class _Analysis:
    text: str
    tokens: tuple[str, ...]
    token_set: frozenset[str]
    quantities: tuple[_Quantity, ...]
    constraints: tuple[_Constraint, ...]
    clocks: tuple[int, ...]
    windows: tuple[tuple[int, int], ...]
    negations: int
    universal: bool
    restrictive: bool
    services: frozenset[str]
    bilingual: bool


def _zh_int(token: str) -> int:
    """Convert a small Chinese numeral (<= 千) into an integer."""

    total = 0
    current = 0
    for char in token:
        if char in _ZH_NUMERALS:
            current = _ZH_NUMERALS[char]
        elif char == "十":
            total += (current or 1) * 10
            current = 0
        elif char == "百":
            total += (current or 1) * 100
            current = 0
        elif char == "千":
            total += (current or 1) * 1000
            current = 0
    return total + current


def _normalize_text(text: str) -> str:
    """Lowercase, unify dashes/comparators and map Chinese terms to English."""

    normalized = text.lower()
    for source, target in (("–", "-"), ("—", "-"), ("−", "-"), ("≤", "<="), ("≥", ">=")):
        normalized = normalized.replace(source, target)
    normalized = re.sub(
        r"百分之([" + _ZH_DIGITS + r"]+)",
        lambda match: f" {_zh_int(match.group(1))} percent ",
        normalized,
    )
    normalized = re.sub(
        r"([" + _ZH_DIGITS + r"]+)\s*(毫秒|分钟|小时|秒|倍)",
        lambda match: f" {_zh_int(match.group(1))} {_ZH_UNIT_TERMS[match.group(2)]} ",
        normalized,
    )
    for source, target in _ZH_TERMS:
        normalized = normalized.replace(source, target)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


def _unit_info(raw_unit: str) -> tuple[str, float, str] | None:
    return _UNIT_ALIASES.get(raw_unit.lower().strip())


def _count_negations(text: str) -> int:
    return len(_NEGATION_RE.findall(text))


def _coverage_tokens(text: str) -> list[str]:
    """Return stemmed content terms; numbers, clocks and markers are removed."""

    masked = _QUANTITY_RE.sub(" ", text)
    masked = _CLOCK_RE.sub(" ", masked)
    masked = _ISO_DATE_RE.sub(" ", masked)
    terms: list[str] = []
    for raw in _HARD_TOKEN_RE.findall(masked):
        term = _HARD_SYNONYMS.get(raw, raw)
        term = _stem(term)
        if len(term) <= 1 or term in _HARD_FILLER or term in _UNIT_ALIASES:
            continue
        if _SERVICE_RE.fullmatch(term):
            continue
        terms.append(term)
    return terms


def _context_of(text: str, start: int, end: int, radius: int = 32) -> frozenset[str]:
    window = text[max(0, start - radius): min(len(text), end + radius)]
    return frozenset(_coverage_tokens(window))


def _extract_quantities(text: str) -> list[_Quantity]:
    quantities: list[_Quantity] = []
    for match in _QUANTITY_RE.finditer(text):
        info = _unit_info(match.group(2))
        if info is None:
            continue
        family, factor, unit = info
        quantities.append(_Quantity(
            value=float(match.group(1)) * factor,
            unit=unit,
            family=family,
            context=_context_of(text, match.start(), match.end()),
            span=(match.start(), match.end()),
        ))
    return quantities


def _quantity_at(text: str, match: re.Match[str], value_group: int, unit_group: int) -> _Quantity | None:
    info = _unit_info(match.group(unit_group))
    if info is None:
        return None
    family, factor, unit = info
    start, end = match.span(value_group)[0], match.span(unit_group)[1]
    return _Quantity(
        value=float(match.group(value_group)) * factor,
        unit=unit,
        family=family,
        context=_context_of(text, start, end),
        span=(start, end),
    )


def _extract_constraints(text: str) -> list[_Constraint]:
    """Parse explicit range/comparison statements; unparsed numbers stay equalities."""

    specs: list[tuple[str, re.Pattern[str], int, int, int, int]] = []

    def spec(kind: str, pattern: str, value_groups: tuple[int, int], unit_groups: tuple[int, int]) -> None:
        specs.append((kind, re.compile(pattern), value_groups[0], unit_groups[0], value_groups[1], unit_groups[1]))

    spec("between", rf"between\s+({_NUM})\s*{_UNIT_PATTERN}\s*(?:and|to)\s+({_NUM})\s*{_UNIT_PATTERN}",
         (1, 3), (2, 4))
    spec("between", rf"({_NUM})\s*{_UNIT_PATTERN}\s*(?:-|~|to)\s*({_NUM})\s*{_UNIT_PATTERN}",
         (1, 3), (2, 4))
    spec("upper_inclusive", rf"(?:at most|no more than|up to|not more than|or less|or lower|<=)\s*"
                             rf"({_NUM})\s*{_UNIT_PATTERN}", (1, 0), (2, 0))
    spec("upper_exclusive", rf"(?:below|under|less than|fewer than|<)\s*({_NUM})\s*{_UNIT_PATTERN}",
         (1, 0), (2, 0))
    spec("lower_inclusive", rf"(?:at least|no less than|not less than|>=)\s*({_NUM})\s*{_UNIT_PATTERN}",
         (1, 0), (2, 0))
    spec("lower_exclusive", rf"(?:above|over|greater than|more than|exceeds?|>)\s*({_NUM})\s*{_UNIT_PATTERN}",
         (1, 0), (2, 0))
    spec("upper_inclusive", rf"({_NUM})\s*{_UNIT_PATTERN}\s+or\s+(?:less|lower|fewer)", (1, 0), (2, 0))
    spec("lower_inclusive", rf"({_NUM})\s*{_UNIT_PATTERN}\s+or\s+(?:more|greater|higher)", (1, 0), (2, 0))

    constraints: list[_Constraint] = []
    for kind, pattern, value_a, unit_a, value_b, unit_b in specs:
        for match in pattern.finditer(text):
            first = _quantity_at(text, match, value_a, unit_a)
            if first is None:
                continue
            second = _quantity_at(text, match, value_b, unit_b) if value_b else None
            if unit_b and second is None:
                continue
            if kind == "between":
                if second is None or second.family != first.family:
                    continue
                low, high = sorted((first, second), key=lambda item: item.value)
                constraints.append(_Constraint(kind, low, high, (low.span, high.span)))
            elif kind.startswith("upper"):
                constraints.append(_Constraint(kind, None, first, (first.span,)))
            else:
                constraints.append(_Constraint(kind, first, None, (first.span,)))

    # "between 4 and 6 percent" and "5-10 percent" state the unit only once.
    implicit_patterns = (
        re.compile(rf"between\s+({_NUM})\s*(?:and|to)\s+({_NUM})\s*{_UNIT_PATTERN}"),
        re.compile(rf"(?<![a-z0-9_.:])({_NUM})\s*(?:-|~|to)\s*({_NUM})\s*{_UNIT_PATTERN}"),
    )
    for pattern in implicit_patterns:
        for match in pattern.finditer(text):
            info = _unit_info(match.group(3))
            if info is None:
                continue
            family, factor, unit = info
            context = _context_of(text, match.start(), match.end())
            low_value, high_value = sorted(
                (float(match.group(1)) * factor, float(match.group(2)) * factor)
            )
            low = _Quantity(low_value, unit, family, context, (match.start(1), match.end(1)))
            high = _Quantity(high_value, unit, family, context, (match.start(2), match.end(3)))
            constraints.append(_Constraint("between", low, high, (low.span, high.span)))

    unique: list[_Constraint] = []
    seen: set[tuple[Any, ...]] = set()
    for constraint in constraints:
        key = (
            constraint.kind,
            constraint.low.value if constraint.low else None,
            constraint.high.value if constraint.high else None,
            constraint.spans,
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(constraint)
    return unique


def _extract_clocks(text: str) -> list[int]:
    return [int(match.group(1)) * 60 + int(match.group(2)) for match in _CLOCK_RE.finditer(text)]


def _extract_windows(text: str) -> list[tuple[int, int]]:
    windows: list[tuple[int, int]] = []
    for match in _WINDOW_RE.finditer(text):
        clocks = _extract_clocks(match.group(0))
        if len(clocks) < 2:
            continue
        start, end = clocks[0], clocks[1]
        if start != end:
            windows.append((min(start, end), max(start, end)))
    return windows


def _analyze(text: str) -> _Analysis:
    normalized = _normalize_text(text)
    tokens = tuple(_coverage_tokens(normalized))
    return _Analysis(
        text=normalized,
        tokens=tokens,
        token_set=frozenset(tokens),
        quantities=tuple(_extract_quantities(normalized)),
        constraints=tuple(_extract_constraints(normalized)),
        clocks=tuple(_extract_clocks(normalized)),
        windows=tuple(_extract_windows(normalized)),
        negations=_count_negations(normalized),
        universal=bool(_UNIVERSAL_RE.search(normalized)),
        restrictive=bool(_RESTRICTIVE_RE.search(normalized)),
        services=frozenset(_SERVICE_RE.findall(normalized)),
        bilingual=bool(_ZH_CHAR_RE.search(text)),
    )


def _best_clause(analysis: _Analysis, claim_tokens: frozenset[str]) -> tuple[str, int]:
    """Return the best-matching clause of a source and its negation count.

    Polarity is a clause-level property: a negation in an unrelated clause must
    not veto an otherwise supported claim.
    """

    clauses = [clause.strip() for clause in _CLAUSE_RE.split(analysis.text) if clause.strip()]
    if not clauses:
        return analysis.text, analysis.negations
    best_clause = clauses[0]
    best_key = (-1, -1)
    for clause in clauses:
        overlap = len(frozenset(_coverage_tokens(clause)) & claim_tokens)
        key = (overlap, -len(clause))
        if key > best_key:
            best_key = key
            best_clause = clause
    return best_clause, _count_negations(best_clause)


def _match_quantity(anchor: _Quantity, candidates: tuple[_Quantity, ...]) -> _Quantity | None:
    if not candidates:
        return None
    same_family = [item for item in candidates if item.family == anchor.family]
    pool = same_family or list(candidates)
    best = max(
        pool,
        key=lambda item: (len(anchor.context & item.context), -abs(item.span[0] - anchor.span[0])),
    )
    if not same_family and not (anchor.context & best.context):
        return None
    return best


def _close(left: float, right: float) -> bool:
    return abs(left - right) <= max(_NUMERIC_TOLERANCE, _NUMERIC_TOLERANCE * max(abs(left), abs(right)))


def _check_equality(quantity: _Quantity, quantities: tuple[_Quantity, ...]) -> tuple[str, str]:
    matched = _match_quantity(quantity, quantities)
    if matched is None:
        return "unverifiable", "numeric_unverifiable"
    if matched.family != quantity.family:
        return "conflict", "unit_family_conflict"
    if _close(matched.value, quantity.value):
        if matched.unit != quantity.unit:
            return "ok", "unit_equivalent"
        return "ok", "numeric_match"
    if matched.unit != quantity.unit:
        return "conflict", "unit_conflict"
    return "conflict", "numeric_value_conflict"


def _check_constraint(constraint: _Constraint, quantities: tuple[_Quantity, ...]) -> tuple[str, str]:
    anchor = constraint.low if constraint.kind == "between" else (constraint.high or constraint.low)
    if anchor is None:
        return "unverifiable", "numeric_unverifiable"
    matched = _match_quantity(anchor, quantities)
    if matched is None:
        return "unverifiable", "numeric_unverifiable"
    if matched.family != anchor.family:
        return "conflict", "unit_family_conflict"
    value = matched.value
    if constraint.kind == "between":
        assert constraint.low is not None and constraint.high is not None
        if constraint.low.value <= value <= constraint.high.value:
            return "ok", "range_satisfied"
        return "conflict", "numeric_range_conflict"
    if constraint.kind == "upper_inclusive":
        ok = value <= constraint.high.value  # type: ignore[union-attr]
    elif constraint.kind == "upper_exclusive":
        ok = value < constraint.high.value  # type: ignore[union-attr]
    elif constraint.kind == "lower_inclusive":
        ok = value >= constraint.low.value  # type: ignore[union-attr]
    else:  # lower_exclusive
        ok = value > constraint.low.value  # type: ignore[union-attr]
    return ("ok", "range_satisfied") if ok else ("conflict", "numeric_range_conflict")


def _window_contained(window: tuple[int, int], windows: tuple[tuple[int, int], ...],
                      clocks: tuple[int, ...]) -> bool:
    start, end = window
    for source_start, source_end in windows:
        if source_start <= start and end <= source_end:
            return True
    if windows:
        return False
    points = sorted(set(clocks))
    return len(points) >= 2 and points[0] <= start and end <= points[-1]


def _point_covered(point: int, windows: tuple[tuple[int, int], ...], clocks: tuple[int, ...]) -> bool:
    for source_start, source_end in windows:
        if source_start <= point <= source_end:
            return True
    return point in clocks


def _time_check(claim: _Analysis, windows: tuple[tuple[int, int], ...],
                clocks: tuple[int, ...]) -> str:
    """Return a stable time-window reason code (``not_applicable`` if unused)."""

    if claim.windows:
        if not windows and len(set(clocks)) < 2:
            return "time_window_unverifiable"
        if not all(_window_contained(window, windows, clocks) for window in claim.windows):
            return "outside_time_window"
        return "time_window_satisfied"
    if claim.clocks:
        if not windows and not clocks:
            return "time_window_unverifiable"
        if not all(_point_covered(point, windows, clocks) for point in claim.clocks):
            return "outside_time_window"
        return "time_window_satisfied"
    return "not_applicable"


def _matched_spans(claim_tokens: tuple[str, ...], source_text: str) -> tuple[list[str], list[dict[str, int]]]:
    index: dict[str, tuple[int, int]] = {}
    for token, start, end in _tokenize(source_text):
        index.setdefault(_stem(token), (start, end))
    matched: list[str] = []
    spans: list[dict[str, int]] = []
    for token in claim_tokens:
        position = index.get(token)
        if position is None:
            continue
        matched.append(token)
        spans.append({"start": position[0], "end": position[1]})
    return matched, spans


def _verdict(
    status: str,
    reason: str,
    reasons: list[str],
    checks: dict[str, str],
    coverage: float,
    matched_terms: list[str],
    spans: list[dict[str, int]],
) -> dict[str, Any]:
    return {
        "status": status,
        "support_score": round(coverage, 4),
        "matched_terms": matched_terms,
        "spans": spans,
        "reason": reason,
        "reasons": reasons,
        "checks": checks,
    }


def _validity_window_check(claim_text: str, source: GroundingSource) -> str | None:
    """Check ISO-date claims against ``valid_from``/``valid_to`` metadata.

    The check is skipped when the source declares no window or the claim states
    no date; a date outside the window rejects the citation. Version strings are
    not parsed as timestamps, so "version time" must be expressed as an ISO date
    in the claim for this rule to fire.
    """

    start = (source.valid_from or "").strip()[:10]
    end = (source.valid_to or "").strip()[:10]
    if not start and not end:
        return None
    dates = _ISO_DATE_RE.findall(_normalize_text(claim_text))
    if not dates:
        return None
    for date in dates:
        if start and date < start:
            return "outside_time_window"
        if end and date > end:
            return "outside_time_window"
    return "time_window_satisfied"


def _union_check(claim: _Analysis, pool: list[_Analysis]) -> str | None:
    """Re-verify numerics and time windows against the union of cited sources."""

    quantities = tuple(quantity for analysis in pool for quantity in analysis.quantities)
    windows = tuple(window for analysis in pool for window in analysis.windows)
    clocks = tuple(clock for analysis in pool for clock in analysis.clocks)
    constrained_spans = {span for constraint in claim.constraints for span in constraint.spans}
    for constraint in claim.constraints:
        outcome, code = _check_constraint(constraint, quantities)
        if outcome in {"conflict", "unverifiable"}:
            return code
    for quantity in claim.quantities:
        if quantity.span in constrained_spans:
            continue
        outcome, code = _check_equality(quantity, quantities)
        if outcome in {"conflict", "unverifiable"}:
            return code
    code = _time_check(claim, windows, clocks)
    if code in {"time_window_unverifiable", "outside_time_window"}:
        return code
    return None


def _judge(claim: _Analysis, source: _Analysis, source_text: str,
           validity: str | None = None) -> dict[str, Any]:
    """Judge one claim against one active source; deterministic and pure."""

    coverage = (
        len(claim.token_set & source.token_set) / len(claim.token_set)
        if claim.token_set else 0.0
    )
    matched_terms, spans = _matched_spans(claim.tokens, source_text)
    checks: dict[str, str] = {}

    # 1. Scope: a universal claim needs universal evidence.
    if claim.universal and not source.universal:
        checks["scope"] = "scope_widened"
        checks["source_scope"] = "restrictive" if source.restrictive else "singular"
        return _verdict("unsupported", "scope_widened", ["scope_widened"], checks, coverage,
                        matched_terms, spans)
    if claim.services and source.services and not (claim.services & source.services):
        checks["scope"] = "scope_conflict"
        return _verdict("unsupported", "scope_conflict", ["scope_conflict"], checks, coverage,
                        matched_terms, spans)
    checks["scope"] = "ok"

    # 2. Polarity: negation parity is compared on the best-matching clause.
    clause, source_negations = _best_clause(source, claim.token_set)
    checks["polarity"] = "ok"
    if claim.negations % 2 != source_negations % 2:
        reason = (
            "double_negation_conflict"
            if max(claim.negations, source_negations) >= 2
            else "polarity_conflict"
        )
        checks["polarity"] = reason
        return _verdict("unsupported", reason, [reason], checks, coverage, matched_terms, spans)

    # 3. Numeric compatibility: unit conversion, equality and range checks.
    reasons: list[str] = []
    constrained_spans = {span for constraint in claim.constraints for span in constraint.spans}
    for constraint in claim.constraints:
        outcome, code = _check_constraint(constraint, source.quantities)
        checks["numeric"] = code
        if outcome in {"conflict", "unverifiable"}:
            return _verdict("unsupported", code, [code], checks, coverage, matched_terms, spans)
        reasons.append(code)
    for quantity in claim.quantities:
        if quantity.span in constrained_spans:
            continue
        outcome, code = _check_equality(quantity, source.quantities)
        checks["numeric"] = code
        if outcome in {"conflict", "unverifiable"}:
            return _verdict("unsupported", code, [code], checks, coverage, matched_terms, spans)
        reasons.append(code)
    checks.setdefault("numeric", "not_applicable" if not claim.quantities else "ok")

    # 4. Time window: the claimed interval must sit inside the evidence window.
    time_code = _time_check(claim, source.windows, source.clocks)
    checks["time_window"] = time_code
    if time_code in {"time_window_unverifiable", "outside_time_window"}:
        return _verdict("unsupported", time_code, [time_code], checks, coverage,
                        matched_terms, spans)
    if time_code == "time_window_satisfied":
        reasons.append(time_code)

    # 4b. Evidence validity window from source metadata (valid_from/valid_to).
    if validity == "outside_time_window":
        checks["validity_window"] = validity
        return _verdict("unsupported", validity, [validity], checks, coverage,
                        matched_terms, spans)
    if validity == "time_window_satisfied":
        checks["validity_window"] = validity
        reasons.append(validity)

    # 5. Lexical coverage after the structural checks passed.
    if not claim.token_set and not reasons:
        coverage = 0.0
    if coverage >= 0.8:
        if claim.bilingual or source.bilingual:
            reasons.append("bilingual_normalized_match")
        reasons.append("lexical_support")
        reason = next(
            (code for code in _SUPPORT_REASON_PRIORITY if code in reasons),
            "lexical_support",
        )
        return _verdict("supported", reason, reasons, checks, coverage, matched_terms, spans)
    if coverage >= 0.35:
        return _verdict("partial", "partial_lexical_support", ["partial_lexical_support"],
                        checks, coverage, matched_terms, spans)
    return _verdict("unsupported", "insufficient_coverage", ["insufficient_coverage"],
                    checks, coverage, matched_terms, spans)


def ground_claims_hardened(
    claims: Iterable[GroundingClaim | dict[str, Any]],
    sources: Iterable[GroundingSource | dict[str, Any]],
) -> dict[str, Any]:
    """Hardened claim-to-span gate with stable reason codes per citation.

    Same inputs and same top-level result shape as :func:`ground_claims`. Each
    citation entry additionally carries ``reason`` (primary snake_case code),
    ``reasons`` (all applicable codes) and ``checks`` (per-rule outcome). The
    gate stays deterministic: no model call, no network, no randomness.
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
                valid_from=str(source["valid_from"]) if source.get("valid_from") else None,
                valid_to=str(source["valid_to"]) if source.get("valid_to") else None,
            ))
    catalog = {source.source_id: source for source in normalized_sources}
    analyses = {source.source_id: _analyze(source.text) for source in normalized_sources}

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
        claim_analysis = _analyze(claim.text)
        citation_results: list[dict[str, Any]] = []
        active: list[tuple[str, _Analysis]] = []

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
            analysis = analyses[source_id]
            verdict = _judge(
                claim_analysis,
                analysis,
                source.text,
                _validity_window_check(claim.text, source),
            )
            verdict.update({
                "source_id": source.source_id,
                "source_type": source.source_type,
                "version": source.version,
            })
            citation_results.append(verdict)
            active.append((source_id, analysis))
            if verdict["status"] == "supported" and source_id not in accepted:
                accepted.append(source_id)
            elif verdict["status"] == "partial" and source_id not in review:
                review.append(source_id)

        # Cross-source composition: only when no citation contradicts the claim
        # and at least two sources each contribute evidence for different terms.
        supported = any(item.get("status") == "supported" for item in citation_results)
        conflict = any(item.get("reason") in _HARD_CONFLICT_REASONS for item in citation_results)
        if not supported and not conflict and len(active) >= 2 and claim_analysis.token_set:
            contribution = [
                (source_id, analysis.token_set & claim_analysis.token_set)
                for source_id, analysis in active
            ]
            contributing = [(source_id, terms) for source_id, terms in contribution if terms]
            union = set().union(*(terms for _, terms in contributing)) if contributing else set()
            combined = len(union) / len(claim_analysis.token_set)
            if (
                len(contributing) >= 2
                and combined >= 0.8
                and _union_check(claim_analysis, [analysis for _, analysis in active]) is None
            ):
                active_ids = {source_id for source_id, _ in active}
                for item in citation_results:
                    if item.get("source_id") not in active_ids:
                        continue
                    item["status"] = "supported"
                    item["reason"] = "cross_source_composition"
                    item["reasons"] = ["cross_source_composition"]
                    item["support_score"] = round(combined, 4)
                    if item["source_id"] not in accepted:
                        accepted.append(item["source_id"])
                    if item["source_id"] in review:
                        review.remove(item["source_id"])

        viable = [item for item in citation_results if item.get("status") in {"supported", "partial"}]
        supported_items = [item for item in viable if item.get("status") == "supported"]
        if supported_items:
            claim_status = "supported"
            claim_reason = supported_items[0]["reason"]
        elif any(item.get("status") == "partial" for item in viable):
            claim_status = "partial"
            claim_reason = "partial_lexical_support"
        else:
            claim_status = "unsupported"
            claim_reason = next(
                (item["reason"] for item in citation_results if item.get("reason") in _CONFLICT_REASONS),
                next(
                    (item["reason"] for item in citation_results if item.get("reason")),
                    "insufficient_coverage",
                ),
            )
        claim_reasons = sorted({item["reason"] for item in citation_results if item.get("reason")})
        results.append({
            "claim_id": claim.claim_id,
            "claim": claim.text,
            "status": claim_status,
            "reason": claim_reason,
            "reasons": claim_reasons,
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
