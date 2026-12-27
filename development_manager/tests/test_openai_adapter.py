import json

import httpx
import pytest

from development_manager.intelligence.openai_adapter import (
    OpenAIAdapter,
)


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.setenv(
        "OPENAI_API_KEY",
        "unit-test-key",
    )

    monkeypatch.setenv(
        "OPENAI_MODEL",
        "test-model",
    )

    return OpenAIAdapter()


def valid_response():
    return {
        "status": "completed",
        "model": "test-model",
        "output": [
            {
                "type": "reasoning",
            },
            {
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Analysis complete",
                    },
                ],
            },
        ],
        "usage": {
            "input_tokens": 100,
            "output_tokens": 50,
        },
    }


def mock_http(monkeypatch, handler):
    original = httpx.AsyncClient

    def factory(**kwargs):
        return original(
            transport=httpx.MockTransport(handler),
            **kwargs,
        )

    monkeypatch.setattr(httpx, "AsyncClient", factory)


def test_missing_api_key(monkeypatch):
    monkeypatch.delenv(
        "OPENAI_API_KEY",
        raising=False,
    )

    with pytest.raises(RuntimeError):
        OpenAIAdapter(model="test-model")


def test_missing_model(monkeypatch):
    monkeypatch.setenv(
        "OPENAI_API_KEY",
        "unit-test-key",
    )

    monkeypatch.delenv(
        "OPENAI_MODEL",
        raising=False,
    )

    with pytest.raises(ValueError):
        OpenAIAdapter()


@pytest.mark.parametrize(
    "timeout",
    [0, -1, float("inf"), True],
)
def test_invalid_timeout(adapter, timeout):
    with pytest.raises(ValueError):
        OpenAIAdapter(timeout=timeout)


async def test_successful_response(adapter, monkeypatch):
    def handler(request):
        assert str(request.url) == (
            "https://api.openai.com/v1/responses"
        )

        assert request.headers["Authorization"] == (
            "Bearer unit-test-key"
        )

        payload = json.loads(request.content)

        assert payload["model"] == "test-model"
        assert payload["input"] == "Analyze source code"
        assert payload["instructions"] == "Review code"
        assert payload["max_output_tokens"] == 4096
        assert payload["store"] is False

        return httpx.Response(
            200,
            json=valid_response(),
        )

    mock_http(monkeypatch, handler)

    result = await adapter.complete(
        "Analyze source code",
        system="Review code",
    )

    assert result.text == "Analysis complete"
    assert result.model == "test-model"
    assert result.tokens_in == 100
    assert result.tokens_out == 50


@pytest.mark.parametrize(
    "status",
    [302, 401, 403, 429, 500, 503],
)
async def test_http_errors(
    adapter,
    monkeypatch,
    status,
):
    calls = []

    def handler(request):
        calls.append(request)

        return httpx.Response(
            status,
            json={"error": "private-response-data"},
        )

    mock_http(monkeypatch, handler)

    with pytest.raises(RuntimeError) as error:
        await adapter.complete("Test")

    assert str(status) in str(error.value)
    assert "private-response-data" not in str(error.value)
    assert len(calls) == 1


async def test_invalid_json(adapter, monkeypatch):
    mock_http(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            text="Invalid JSON",
        ),
    )

    with pytest.raises(RuntimeError):
        await adapter.complete("Test")


async def test_incomplete_response(adapter, monkeypatch):
    data = valid_response()
    data["status"] = "incomplete"

    mock_http(
        monkeypatch,
        lambda request: httpx.Response(200, json=data),
    )

    with pytest.raises(RuntimeError):
        await adapter.complete("Test")


async def test_refusal(adapter, monkeypatch):
    data = valid_response()

    data["output"][1]["content"] = [
        {"type": "refusal", "refusal": "Declined"}
    ]

    mock_http(
        monkeypatch,
        lambda request: httpx.Response(200, json=data),
    )

    with pytest.raises(RuntimeError, match="declined"):
        await adapter.complete("Test")


@pytest.mark.parametrize(
    "tokens",
    [-1, True, None, "100"],
)
async def test_invalid_token_usage(
    adapter,
    monkeypatch,
    tokens,
):
    data = valid_response()
    data["usage"]["input_tokens"] = tokens

    mock_http(
        monkeypatch,
        lambda request: httpx.Response(200, json=data),
    )

    with pytest.raises(RuntimeError):
        await adapter.complete("Test")


async def test_timeout(adapter, monkeypatch):
    def handler(request):
        raise httpx.ReadTimeout(
            "private-network-details",
            request=request,
        )

    mock_http(monkeypatch, handler)

    with pytest.raises(RuntimeError) as error:
        await adapter.complete("Test")

    assert "timed out" in str(error.value)
    assert "private-network-details" not in str(error.value)


async def test_secrets_are_masked(adapter, monkeypatch):
    secret = "private-password-value"

    def handler(request):
        payload = json.loads(request.content)

        assert secret not in payload["input"]
        assert "unit-test-key" not in payload["input"]

        return httpx.Response(200, json=valid_response())

    mock_http(monkeypatch, handler)

    await adapter.complete(
        f"password={secret} key=unit-test-key"
    )


async def test_input_limit(adapter):
    adapter = OpenAIAdapter(
        max_input_chars=10,
    )

    with pytest.raises(ValueError):
        await adapter.complete("x" * 11)
