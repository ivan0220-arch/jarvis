import pytest

from development_manager.intelligence.model_adapter import ModelResponse
from development_manager.knowledge.token_usage import TokenUsageTracker
from development_manager.tools.llm_tool import LLMTool
from development_manager.core.tool import ToolRequest


class FakeAdapter:
    """Заглушка адаптера — не требует API-ключа."""

    name = "deepseek-chat"

    async def complete(self, prompt: str, system: str = "") -> ModelResponse:
        return ModelResponse(
            text=f"echo: {prompt}",
            model="deepseek-chat",
            tokens_in=100,
            tokens_out=50,
        )


async def test_llm_tool_with_tracker_records_usage(tmp_path):
    """#164: LLMTool пишет расход в TokenUsageTracker."""
    tracker = TokenUsageTracker(tmp_path / "usage.sqlite3")
    tool = LLMTool(FakeAdapter(), tracker=tracker)

    result = await tool.run(
        ToolRequest(
            name="llm",
            arguments={"prompt": "hello"},
            context={"agent": "Developer Agent", "task_id": "T-1"},
        )
    )

    assert result.success is True
    assert result.output["text"] == "echo: hello"
    assert result.output["tokens_in"] == 100
    assert result.output["tokens_out"] == 50
    assert tracker.total_cost(days=1) > 0
    stats = tracker.total_tokens(days=1)
    assert stats["tokens_in"] == 100
    assert stats["tokens_out"] == 50


async def test_llm_tool_without_tracker():
    """LLMTool работает и без трекера."""
    tool = LLMTool(FakeAdapter())
    result = await tool.run(
        ToolRequest(name="llm", arguments={"prompt": "hi"}, context={})
    )
    assert result.success is True
    assert result.output["text"] == "echo: hi"


def test_deepseek_adapter_requires_key(monkeypatch):
    """#23: DeepSeekAdapter падает без DEEPSEEK_API_KEY."""
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    from development_manager.intelligence.deepseek_adapter import DeepSeekAdapter

    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
        DeepSeekAdapter()


async def test_llm_tool_budget_exceeded(tmp_path):
    """#167: при превышении дневного бюджета LLMTool блокирует вызов."""
    tracker = TokenUsageTracker(tmp_path / "usage.sqlite3")

    # Записываем расход, который уже превышает бюджет
    tracker.record(
        agent="test",
        model="deepseek-chat",
        tokens_in=1_000_000,
        tokens_out=1_000_000,
    )

    tool = LLMTool(
        FakeAdapter(),
        tracker=tracker,
        daily_budget_usd=0.01,
    )
    result = await tool.run(
        ToolRequest(name="llm", arguments={"prompt": "hi"}, context={})
    )

    assert result.success is False
    assert "budget" in result.error.lower()
    assert "exceeded" in result.error.lower()