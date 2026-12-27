import pytest

from development_manager.core.tool import ToolRequest

from development_manager.intelligence.model_adapter import (
    ModelResponse,
)

from development_manager.knowledge.token_usage import (
    TokenUsageTracker,
)

from development_manager.tools.llm_tool import LLMTool


class FakeAdapter:
    def __init__(self, model):
        self.model = model
        self.calls = 0

    def estimate_cost(self, prompt, system, pricing):
        return 0.01

    async def complete(self, prompt, system=""):
        self.calls += 1

        return ModelResponse(
            text=f"{self.model}: {prompt}",
            model=self.model,
            tokens_in=1000,
            tokens_out=1000,
        )


@pytest.fixture
def tracker(tmp_path):
    return TokenUsageTracker(
        tmp_path / "usage.sqlite3"
    )


@pytest.fixture
def adapters():
    return (
        FakeAdapter("deepseek-chat"),
        FakeAdapter("test-gpt-model"),
    )


def request(provider="default"):
    return ToolRequest(
        name="llm",
        arguments={
            "prompt": "Analyze code",
            "provider": provider,
        },
        context={
            "agent": "Architect Agent",
        },
    )


def make_tool(adapters, tracker, budget=10):
    default, gpt = adapters

    return LLMTool(
        default,
        tracker,
        daily_budget_usd=budget,
        openai_adapter=gpt,
        openai_pricing=(2.0, 8.0),
    )


async def test_default_provider_unchanged(
    adapters, tracker
):
    tool = make_tool(adapters, tracker)

    result = await tool.run(request())

    assert result.success
    assert result.output["model"] == "deepseek-chat"
    assert adapters[0].calls == 1
    assert adapters[1].calls == 0


async def test_openai_provider_selected(
    adapters, tracker
):
    tool = make_tool(adapters, tracker)

    result = await tool.run(request("openai"))

    assert result.success
    assert result.output["model"] == "test-gpt-model"
    assert adapters[0].calls == 0
    assert adapters[1].calls == 1


async def test_openai_cost_is_recorded(
    adapters, tracker
):
    tool = make_tool(adapters, tracker)

    result = await tool.run(request("openai"))

    assert result.success
    assert tracker.total_cost() == pytest.approx(0.01)


async def test_combined_cost_and_model_stats(
    adapters, tracker
):
    tool = make_tool(adapters, tracker)

    await tool.run(request())
    await tool.run(request("openai"))

    stats = tracker.stats_by_model()

    assert len(stats) == 2

    assert {
        item["model"] for item in stats
    } == {
        "deepseek-chat",
        "test-gpt-model",
    }

    assert tracker.total_cost() > 0.01


async def test_openai_requires_configuration(
    adapters, tracker
):
    tool = LLMTool(adapters[0], tracker)

    result = await tool.run(request("openai"))

    assert not result.success
    assert adapters[1].calls == 0


async def test_openai_requires_pricing(
    adapters, tracker
):
    tool = LLMTool(
        adapters[0],
        tracker,
        daily_budget_usd=10,
        openai_adapter=adapters[1],
    )

    result = await tool.run(request("openai"))

    assert not result.success
    assert adapters[1].calls == 0


async def test_daily_budget_blocks_openai(
    adapters, tracker
):
    tool = make_tool(
        adapters,
        tracker,
        budget=0.01,
    )

    tracker.record(
        agent="test",
        model="test-gpt-model",
        tokens_in=1000,
        tokens_out=1000,
        pricing_override=(2.0, 8.0),
    )

    result = await tool.run(request("openai"))

    assert not result.success
    assert adapters[1].calls == 0


async def test_unknown_provider(
    adapters, tracker
):
    tool = make_tool(adapters, tracker)

    result = await tool.run(request("unknown"))

    assert not result.success
    assert adapters[0].calls == 0
    assert adapters[1].calls == 0


async def test_accounting_failure_blocks_openai(
    adapters, tracker, monkeypatch
):
    tool = make_tool(adapters, tracker)

    def fail(**kwargs):
        raise OSError("Database unavailable")

    monkeypatch.setattr(tracker, "record", fail)

    first = await tool.run(request("openai"))
    second = await tool.run(request("openai"))

    assert not first.success
    assert not second.success
    assert adapters[1].calls == 1


async def test_no_automatic_fallback(
    adapters, tracker, monkeypatch
):
    tool = make_tool(adapters, tracker)

    async def fail(**kwargs):
        raise RuntimeError("API unavailable")

    monkeypatch.setattr(adapters[1], "complete", fail)

    result = await tool.run(request("openai"))

    assert not result.success
    assert adapters[0].calls == 0


@pytest.mark.parametrize(
    "pricing",
    [(0, 1), (-1, 2), (True, 1), (float("inf"), 1)],
)
def test_invalid_pricing(pricing, adapters):
    with pytest.raises(ValueError):
        LLMTool(
            adapters[0],
            openai_adapter=adapters[1],
            openai_pricing=pricing,
        )
