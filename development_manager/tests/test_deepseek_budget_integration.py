import json

import httpx
import pytest

from development_manager.core.tool import ToolRequest

from development_manager.intelligence.llm_factory import (
    build_llm_tool,
)

from development_manager.knowledge.token_usage import (
    TokenUsageTracker,
)


@pytest.fixture
def tracker(tmp_path):
    return TokenUsageTracker(
        tmp_path / "usage.sqlite3"
    )


@pytest.fixture
def tool(tracker, monkeypatch):
    monkeypatch.setenv(
        "DEEPSEEK_API_KEY", "test-key"
    )

    monkeypatch.setenv(
        "OPENAI_API_KEY", "test-key"
    )

    monkeypatch.setenv(
        "OPENAI_MODEL", "test-gpt-model"
    )

    return build_llm_tool(
        tracker,
        enable_deepseek=True,
        enable_openai=True,
        daily_budget_usd=1.0,
        deepseek_pricing=(1.0, 4.0),
        openai_pricing=(2.0, 8.0),
    )


async def test_deepseek_reserves_and_settles(
    tool, tracker, monkeypatch
):
    original = httpx.AsyncClient

    def handler(request):
        payload = json.loads(request.content)

        assert payload["max_tokens"] == 4096
        assert tracker.reserved_cost() > 0

        return httpx.Response(
            200,
            json={
                "model": "deepseek-chat",
                "choices": [{
                    "message": {
                        "content": "Analysis complete"
                    },
                }],
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 1000,
                },
            },
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(
            transport=httpx.MockTransport(handler),
            **kwargs,
        ),
    )

    result = await tool.run(
        ToolRequest(
            name="llm",
            arguments={"prompt": "Analyze code"},
        )
    )

    assert result.success
    assert tracker.total_cost() == pytest.approx(0.005)
    assert tracker.reserved_cost() == 0


async def test_shared_budget_blocks_deepseek(
    tool, tracker, monkeypatch
):
    assert tracker.reserve(1.0, 1.0)

    async def forbidden(**kwargs):
        pytest.fail("Cloud request must not execute")

    monkeypatch.setattr(
        tool._adapter,
        "complete",
        forbidden,
    )

    result = await tool.run(
        ToolRequest(
            name="llm",
            arguments={"prompt": "Analyze code"},
        )
    )

    assert not result.success


async def test_shared_budget_blocks_openai(
    tool, tracker, monkeypatch
):
    assert tracker.reserve(1.0, 1.0)

    async def forbidden(**kwargs):
        pytest.fail("Cloud request must not execute")

    monkeypatch.setattr(
        tool._openai_adapter,
        "complete",
        forbidden,
    )

    result = await tool.run(
        ToolRequest(
            name="llm",
            arguments={
                "provider": "openai",
                "prompt": "Analyze code",
            },
        )
    )

    assert not result.success


def test_deepseek_requires_owner_pricing(
    tracker, monkeypatch
):
    monkeypatch.setenv(
        "DEEPSEEK_API_KEY", "test-key"
    )

    monkeypatch.delenv(
        "DEEPSEEK_INPUT_USD_PER_MTOK",
        raising=False,
    )

    monkeypatch.delenv(
        "DEEPSEEK_OUTPUT_USD_PER_MTOK",
        raising=False,
    )

    with pytest.raises(ValueError):
        build_llm_tool(
            tracker,
            enable_deepseek=True,
            daily_budget_usd=1.0,
        )


def test_deepseek_cost_estimation(tool):
    adapter = tool._adapter

    estimate = adapter.estimate_cost(
        "Analyze code",
        "",
        (1.0, 4.0),
    )

    assert estimate > 0.016


async def test_deepseek_failure_retains_budget(
    tool, tracker, monkeypatch
):
    async def fail(**kwargs):
        raise RuntimeError("API unavailable")

    monkeypatch.setattr(
        tool._adapter,
        "complete",
        fail,
    )

    result = await tool.run(
        ToolRequest(
            name="llm",
            arguments={"prompt": "Test"},
        )
    )

    assert not result.success
    assert tracker.reserved_cost() > 0
