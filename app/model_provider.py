from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field

from .telemetry import TelemetryObservation, correlated_rollout_version


class SynthesisResult(BaseModel):
    diagnosis: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    citations: list[str] = Field(default_factory=list)
    abstention_detail: str | None = None


_ABSTENTION_MARKERS = (
    re.compile(r"\bevidence\s+is\s+insufficient\b", re.IGNORECASE),
    re.compile(r"\binsufficient\s+evidence\b", re.IGNORECASE),
    re.compile(r"\b(?:cannot|can't|unable\s+to)\s+determine\b", re.IGNORECASE),
    re.compile(r"\b(?:cause|root\s+cause)\s+is\s+unclear\b", re.IGNORECASE),
    re.compile(r"\bnot\s+enough\s+evidence\b", re.IGNORECASE),
    re.compile(r"\bno\s+specific\s+(?:cause|root\s+cause)\b", re.IGNORECASE),
)


def abstention_reason(
    result: SynthesisResult,
    *,
    confidence_floor: float = 0.45,
) -> str | None:
    """Return a stable refusal reason, or ``None`` when synthesis may continue.

    This is deliberately a narrow product boundary. It is only called when the explicit
    abstention policy is enabled; the default provider path remains unchanged. Confidence
    is checked first, then a small set of unambiguous refusal phrases is recognised so a
    low-confidence answer cannot create an approval action merely because it contains a
    plausible noun.
    """

    if result.confidence < confidence_floor:
        return f"confidence {result.confidence:.3f} is below abstention floor {confidence_floor:.3f}"
    diagnosis = str(result.diagnosis or "")
    for marker in _ABSTENTION_MARKERS:
        if marker.search(diagnosis):
            return f"diagnosis contains an explicit abstention marker: {marker.pattern}"
    return None


def normalize_usage(usage: Any) -> dict[str, int]:
    """Extract provider usage counters without retaining raw responses.

    OpenAI-compatible providers expose slightly different cache fields. This
    helper keeps only non-negative integer counters and accepts both the
    OpenAI ``prompt_tokens_details.cached_tokens`` shape and DeepSeek's
    top-level cache counters. It deliberately drops all other response data.
    """
    if not isinstance(usage, dict):
        return {}

    def integer(*values: Any) -> int | None:
        for value in values:
            if isinstance(value, bool):
                continue
            try:
                candidate = int(value)
            except (TypeError, ValueError):
                continue
            if candidate >= 0:
                return candidate
        return None

    details = usage.get("prompt_tokens_details")
    details = details if isinstance(details, dict) else {}
    normalized: dict[str, int] = {}
    mappings = {
        "prompt_tokens": (usage.get("prompt_tokens"), usage.get("input_tokens")),
        "completion_tokens": (usage.get("completion_tokens"), usage.get("output_tokens")),
        "total_tokens": (usage.get("total_tokens"),),
        "cached_tokens": (usage.get("cached_tokens"), details.get("cached_tokens"), usage.get("prompt_cache_hit_tokens")),
        "cache_hit_tokens": (usage.get("cache_hit_tokens"), usage.get("prompt_cache_hit_tokens")),
        "cache_miss_tokens": (usage.get("cache_miss_tokens"), usage.get("prompt_cache_miss_tokens")),
    }
    for key, candidates in mappings.items():
        value = integer(*candidates)
        if value is not None:
            normalized[key] = value
    if "total_tokens" not in normalized and {"prompt_tokens", "completion_tokens"} <= normalized.keys():
        normalized["total_tokens"] = normalized["prompt_tokens"] + normalized["completion_tokens"]
    return normalized


class ModelProvider(Protocol):
    name: str

    def synthesize(
        self,
        incident: dict[str, Any],
        observations: list[Any],
        runbooks: list[dict[str, Any]],
    ) -> SynthesisResult: ...


class DeterministicMockProvider:
    """Offline provider used by tests and the default demo."""

    name = "deterministic-mock"

    def synthesize(self, incident: dict[str, Any], observations: list[Any], runbooks: list[dict[str, Any]]) -> SynthesisResult:
        service = incident["service"]
        telemetry = [item for item in observations if isinstance(item, TelemetryObservation)
                     and item.metadata.get("service", service) == service]
        claims: dict[str, str] = {}
        for item in telemetry:
            if item.source and item.claim:
                claims.setdefault(item.source, item.claim.rstrip("."))
        if claims:
            citations = list(claims)
            citations.extend(book["id"] for book in runbooks[:3] if "id" in book)
            diagnosis = ". ".join(claims.values()) + "."
            version = correlated_rollout_version(service, telemetry)
            if version:
                diagnosis += f" Compare {service} instances on {version} with the previous version to test a rollout regression."
            confidence = 0.89 if version else 0.74
        else:
            target = service if service.strip() and service.strip().casefold() != "unknown" else "the candidate services"
            diagnosis = f"Evidence is insufficient to identify the cause. Collect telemetry for {target} during the alert window."
            confidence = 0.25
            citations = []
        return SynthesisResult(diagnosis=diagnosis, confidence=confidence, citations=citations)


DEFAULT_SYSTEM_PROMPT = (
    "Return only valid JSON matching the requested schema. "
    "Ground every claim in the supplied observations or runbooks."
)

ABSTENTION_SYSTEM_PROMPT = (
    "Return only valid JSON with fields diagnosis, confidence (0..1), citations. "
    "Ground every sentence in the supplied observations, runbook, or approved memory. "
    "If the supplied evidence does not identify a specific cause, you must abstain: "
    "set confidence below 0.45 and state that the evidence is insufficient and what is "
    "missing. Never infer a cause from the service name, and never cite a source that "
    "is not in the input."
)

SYSTEM_PROMPTS = {
    "default": DEFAULT_SYSTEM_PROMPT,
    "abstain": ABSTENTION_SYSTEM_PROMPT,
}


@dataclass
class OpenAICompatibleProvider:
    """Provider for local, self-hosted, or hosted OpenAI-compatible endpoints.

    No request is made until ``synthesize`` is called explicitly. The provider
    accepts an injected ``httpx.Client`` so tests never need a real API key.
    ``system_prompt`` defaults to the historical instruction so callers that do
    not pass one keep byte-identical requests.
    """

    base_url: str
    api_key: str
    model: str
    timeout_seconds: float = 30.0
    client: httpx.Client | None = None
    name: str = "openai-compatible"
    system_prompt: str | None = None

    def _endpoint(self) -> str:
        base = self.base_url.rstrip("/")
        return base if base.endswith("/chat/completions") else f"{base}/chat/completions"

    def synthesize(self, incident: dict[str, Any], observations: list[Any], runbooks: list[dict[str, Any]]) -> SynthesisResult:
        if not self.base_url or not self.api_key or not self.model:
            raise ValueError("base_url, api_key, and model are required for OpenAICompatibleProvider")
        observation_payload = [
            {
                "source": getattr(item, "source", item.get("source") if isinstance(item, dict) else "unknown"),
                "claim": getattr(item, "claim", item.get("claim") if isinstance(item, dict) else ""),
                "detail": getattr(item, "detail", item.get("detail") if isinstance(item, dict) else ""),
                "confidence": getattr(item, "confidence", item.get("confidence") if isinstance(item, dict) else 0),
            }
            for item in observations
        ]
        prompt = {
            "incident": {key: incident.get(key) for key in ("title", "service", "severity", "summary", "payload")},
            "observations": observation_payload,
            "runbooks": [{key: book.get(key) for key in ("id", "title", "service", "body", "tags")} for book in runbooks[:5]],
            "output_schema": {"diagnosis": "string", "confidence": "number 0..1", "citations": "array of source ids"},
        }
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": self.system_prompt or DEFAULT_SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
        }
        client = self.client or httpx.Client(timeout=self.timeout_seconds)
        close_client = self.client is None
        started = time.perf_counter()
        try:
            response = client.post(self._endpoint(), headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}, json=payload)
            response.raise_for_status()
            body = response.json()
        finally:
            if close_client:
                client.close()
        try:
            content = body["choices"][0]["message"]["content"]
            parsed = json.loads(content) if isinstance(content, str) else content
            result = SynthesisResult.model_validate(parsed)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("provider response did not contain valid structured synthesis JSON") from exc
        # Keep the timing available to callers without polluting the public schema.
        result.__dict__["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
        result.__dict__["usage"] = normalize_usage(body.get("usage"))
        return result


def provider_from_settings(settings: Any) -> ModelProvider:
    """Select a provider without making a network request during app startup.

    ``abstention_policy`` selects the system prompt. It defaults to the historical
    instruction so an unconfigured deployment sends byte-identical requests; the
    ``abstain`` policy is opt-in until its evidence gate clears.
    """

    policy = str(getattr(settings, "abstention_policy", "") or "").strip().lower()
    system_prompt = ABSTENTION_SYSTEM_PROMPT if policy == "abstain" else None
    if settings.llm_base_url and settings.llm_api_key and settings.llm_model:
        return OpenAICompatibleProvider(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            system_prompt=system_prompt,
        )
    return DeterministicMockProvider()
