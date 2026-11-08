import json

import httpx

from app.model_provider import DeterministicMockProvider, OpenAICompatibleProvider, normalize_usage, provider_from_settings


def test_mock_provider_is_deterministic():
    result = DeterministicMockProvider().synthesize({"service": "notification-api"}, [], [{"id": "rb-1"}])
    assert result.confidence == 0.89
    assert result.citations == ["rb-1"]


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
