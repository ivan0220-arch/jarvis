from unittest.mock import AsyncMock, MagicMock, Mock

import httpx
import pytest

from development_manager.intelligence.deepseek_adapter import (
    DeepSeekAdapter,
)


@pytest.fixture
def api_key(monkeypatch):
    key = "test-private-key-123456789"
    monkeypatch.setenv("DEEPSEEK_API_KEY", key)
    return key


@pytest.fixture
def client(api_key, monkeypatch):
    instance = AsyncMock()
    context = MagicMock()
    context.__aenter__.return_value = instance

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        Mock(return_value=context),
    )

    return instance


def response(payload, status=200):
    return httpx.Response(
        status,
        json=payload,
        request=httpx.Request(
            "POST",
            "https://api.deepseek.com/v1/chat/completions",
        ),
    )


def valid_payload():
    return {
        "model": "deepseek-chat",
        "choices": [
            {"message": {"content": "Answer"}}
        ],
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 5,
        },
    }


@pytest.mark.parametrize(
    "url",
    [
        "http://api.deepseek.com/v1",
        "https://example.invalid/v1",
        "https://api.deepseek.com.example.invalid/v1",
        "https://user@api.deepseek.com/v1",
        "https://api.deepseek.com:8443/v1",
        "https://api.deepseek.com/v1?query=1",
        "https://api.deepseek.com/v1#fragment",
    ],
)
def test_invalid_base_url(api_key, url):
    with pytest.raises((ValueError, RuntimeError)):
        DeepSeekAdapter(base_url=url)


@pytest.mark.parametrize(
    "key",
    ["test\nkey", "test\rkey"],
)
def test_invalid_api_key(monkeypatch, key):
    monkeypatch.setenv("DEEPSEEK_API_KEY", key)

    with pytest.raises((ValueError, RuntimeError)):
        DeepSeekAdapter()


@pytest.mark.parametrize(
    "timeout",
    [0, -1, float("inf"), True],
)
def test_invalid_timeout(api_key, timeout):
    with pytest.raises((ValueError, RuntimeError)):
        DeepSeekAdapter(timeout=timeout)


@pytest.mark.parametrize(
    "payload",
    [
        {"choices": []},
        {"choices": [{"message": {"content": {}}}]},
        {"choices": [{"message": {"content": "Answer"}}]},
        {
            **valid_payload(),
            "usage": {
                "prompt_tokens": -10,
                "completion_tokens": 5,
            },
        },
        {
            **valid_payload(),
            "usage": {
                "prompt_tokens": True,
                "completion_tokens": 5,
            },
        },
    ],
)
async def test_invalid_api_response(client, payload):
    client.post.return_value = response(payload)

    with pytest.raises(RuntimeError):
        await DeepSeekAdapter().complete("Test")


async def test_valid_api_response(client):
    client.post.return_value = response(valid_payload())

    result = await DeepSeekAdapter().complete("Test")

    assert result.text == "Answer"
    assert result.tokens_in == 10
    assert result.tokens_out == 5


async def test_network_error_masks_key(client, api_key):
    client.post.side_effect = httpx.ConnectError(
        f"Connection failed: {api_key}"
    )

    with pytest.raises(RuntimeError) as error:
        await DeepSeekAdapter().complete("Test")

    assert api_key not in str(error.value)


async def test_redirect_rejected(client):
    client.post.return_value = response(
        valid_payload(),
        status=302,
    )

    with pytest.raises(RuntimeError):
        await DeepSeekAdapter().complete("Test")
