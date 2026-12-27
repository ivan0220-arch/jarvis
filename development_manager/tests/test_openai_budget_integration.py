import asyncio

import pytest

from development_manager.core.tool import ToolRequest

from development_manager.intelligence.model_adapter import (
    LocalEchoAdapter,
    ModelResponse,
)

from development_manager.intelligence.openai_adapter import (
    OpenAIAdapter,
)

from development_manager.knowledge.token_usage import (
    TokenUsageTracker,
)

from development_manager.tools.llm_tool import LLMTool


class BudgetAdapter:
    def __init__(self):
        self.calls = 0

    def estimate_cost(self, prompt, system, pricing):
        return 0.05

    async def complete(self, prompt, system=""):
        self.calls += 1

        return ModelResponse(
            text="Analysis complete",
            model="test-gpt-model",
            tokens_in=1000,
            tokens_out=1000,
        )


@pytest.fixture
def tracker(tmp_path):
    return TokenUsageTracker(
        tmp_path / "usage.sqlite3"
    )


def make_tool(tracker, adapter, budget=1.0):
    return LLMTool(
        LocalEchoAdapter(),
        tracker,
        daily_budget_usd=budget,
        openai_adapter=adapter,
        openai_pricing=(2.0, 8.0),
    )


def request():
    return ToolRequest(
        name="llm",
        arguments={
            "provider": "openai",
            "prompt": "Analyze code",
        },
    )


async def test_reservation_exists_before_call(
    tracker, monkeypatch
):
    adapter = BudgetAdapter()

    original = adapter.complete

    async def complete(**kwargs):
        assert tracker.reserved_cost() == 0.05
        return await original(**kwargs)

    monkeypatch.setattr(adapter, "complete", complete)

    result = await make_tool(
        tracker, adapter
    ).run(request())

    assert result.success
    assert tracker.reserved_cost() == 0
    assert tracker.total_cost() == pytest.approx(0.01)


async def test_insufficient_budget_blocks_request(tracker):
    adapter = BudgetAdapter()

    tool = make_tool(
        tracker,
        adapter,
        budget=0.01,
    )

    result = await tool.run(request())

    assert not result.success
    assert adapter.calls == 0
    assert tracker.reserved_cost() == 0


async def test_failed_api_call_preserves_reservation(
    tracker, monkeypatch
):
    adapter = BudgetAdapter()

    async def fail(**kwargs):
        raise RuntimeError("API unavailable")

    monkeypatch.setattr(adapter, "complete", fail)

    result = await make_tool(
        tracker, adapter
    ).run(request())

    assert not result.success
    assert tracker.reserved_cost() == 0.05


async def test_failed_accounting_preserves_reservation(
    tracker, monkeypatch
):
    adapter = BudgetAdapter()

    def fail(**kwargs):
        raise OSError("Database unavailable")

    monkeypatch.setattr(tracker, "record", fail)

    tool = make_tool(tracker, adapter)

    result = await tool.run(request())

    assert not result.success
    assert tracker.reserved_cost() == 0.05

    second = await tool.run(request())

    assert not second.success
    assert adapter.calls == 1


async def test_concurrent_requests_respect_reservations(
    tracker, monkeypatch
):
    adapter = BudgetAdapter()

    entered = asyncio.Event()
    release = asyncio.Event()

    original = adapter.complete

    async def complete(**kwargs):
        entered.set()
        await release.wait()

        return await original(**kwargs)

    monkeypatch.setattr(adapter, "complete", complete)

    first_tool = make_tool(
        tracker, adapter, budget=0.05
    )

    second_tool = make_tool(
        TokenUsageTracker(tracker.db_path),
        adapter,
        budget=0.05,
    )

    first = asyncio.create_task(
        first_tool.run(request())
    )

    try:
        await asyncio.wait_for(
            entered.wait(),
            timeout=3,
        )

        second = await second_tool.run(request())

        assert not second.success
        assert tracker.reserved_cost() == 0.05

    finally:
        release.set()

        result = await asyncio.wait_for(
            first,
            timeout=3,
        )

    assert result.success
    assert adapter.calls == 1
    assert tracker.reserved_cost() == 0


async def test_cancelled_request_preserves_reservation(
    tracker, monkeypatch
):
    adapter = BudgetAdapter()

    entered = asyncio.Event()

    async def complete(**kwargs):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(adapter, "complete", complete)

    running = asyncio.create_task(
        make_tool(tracker, adapter).run(request())
    )

    await asyncio.wait_for(
        entered.wait(),
        timeout=3,
    )

    running.cancel()

    with pytest.raises(asyncio.CancelledError):
        await running

    assert tracker.reserved_cost() == 0.05


async def test_storage_restart_preserves_unknown_cost(
    tracker, monkeypatch
):
    adapter = BudgetAdapter()

    async def fail(**kwargs):
        raise RuntimeError("Unknown request outcome")

    monkeypatch.setattr(adapter, "complete", fail)

    await make_tool(tracker, adapter).run(request())

    restarted = TokenUsageTracker(tracker.db_path)

    assert restarted.reserved_cost() == 0.05


def test_openai_cost_estimation(monkeypatch):
    monkeypatch.setenv(
        "OPENAI_API_KEY", "test-key"
    )

    adapter = OpenAIAdapter(
        model="test-model",
        max_output_tokens=1000,
    )

    small = adapter.estimate_cost(
        "Test",
        "",
        (2.0, 8.0),
    )

    large = adapter.estimate_cost(
        "Test" * 100,
        "",
        (2.0, 8.0),
    )

    assert small > 0.008
    assert large > small
