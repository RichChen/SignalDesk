import json

import httpx

from app.model_provider import ABSTENTION_SYSTEM_PROMPT, DEFAULT_SYSTEM_PROMPT, DeterministicMockProvider, OpenAICompatibleProvider, normalize_usage, provider_from_settings


def test_mock_provider_is_deterministic():
    provider = DeterministicMockProvider()
    args = ({"service": "notification-api"}, [], [{"id": "rb-1"}])
    result = provider.synthesize(*args)
    assert provider.synthesize(*args) == result
    assert result.confidence < 0.45
    assert "insufficient" in result.diagnosis
    assert result.citations == []


def test_openai_compatible_provider_parses_structured_json():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"diagnosis": "dependency timeout", "confidence": 0.8, "citations": ["rb-1"]})}}], "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17, "prompt_cache_hit_tokens": 4}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleProvider("https://example.test/v1", "test-key", "demo", client=client)
    result = provider.synthesize({"service": "notification-api"}, [], [{"id": "rb-1"}])
    assert result.diagnosis == "dependency timeout"
    assert result.citations == ["rb-1"]
    assert result.usage == {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17, "cached_tokens": 4, "cache_hit_tokens": 4}


def test_usage_normalization_accepts_nested_cache_details():
    assert normalize_usage({"input_tokens": "8", "output_tokens": 3, "prompt_tokens_details": {"cached_tokens": 2}}) == {
        "prompt_tokens": 8,
        "completion_tokens": 3,
        "total_tokens": 11,
        "cached_tokens": 2,
    }


def test_provider_factory_is_offline_by_default():
    class Empty:
        llm_base_url = ""
        llm_api_key = ""
        llm_model = ""
        llm_timeout_seconds = 1

    assert isinstance(provider_from_settings(Empty()), DeterministicMockProvider)


def _capturing_client(seen: dict):
    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps({"diagnosis": "ok", "confidence": 0.5, "citations": []})}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        })

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_default_system_prompt_is_unchanged():
    seen: dict = {}
    provider = OpenAICompatibleProvider("https://example.test/v1", "k", "m", client=_capturing_client(seen))

    provider.synthesize({"service": "svc"}, [], [])

    assert seen["payload"]["messages"][0]["content"] == DEFAULT_SYSTEM_PROMPT


def test_custom_system_prompt_is_sent_verbatim():
    seen: dict = {}
    provider = OpenAICompatibleProvider(
        "https://example.test/v1", "k", "m",
        client=_capturing_client(seen),
        system_prompt="abstain when the evidence is insufficient",
    )

    provider.synthesize({"service": "svc"}, [], [])

    assert seen["payload"]["messages"][0]["content"] == "abstain when the evidence is insufficient"


def test_provider_factory_keeps_the_default_prompt_unless_opted_in():
    class Configured:
        llm_base_url = "https://example.test/v1"
        llm_api_key = "k"
        llm_model = "m"
        llm_timeout_seconds = 5
        abstention_policy = ""

    class Abstaining(Configured):
        abstention_policy = "abstain"

    class Missing(Configured):
        abstention_policy = None

    assert provider_from_settings(Configured()).system_prompt is None
    assert provider_from_settings(Abstaining()).system_prompt == ABSTENTION_SYSTEM_PROMPT
    assert provider_from_settings(Missing()).system_prompt is None
