import asyncio

import pytest

from development_manager.core.tool import ToolResult
from development_manager.intelligence.model_performance import (
    ModelPerformanceMonitor,
    ModelPerformanceError,
    PerformanceOutcome as Outcome,
)


def test_empty_stats():
    monitor = ModelPerformanceMonitor()
    stats = monitor.stats("model-a")

    assert stats.samples == 0
    assert stats.success_rate is None
    assert stats.mean_latency_seconds is None


def test_outcome_statistics():
    monitor = ModelPerformanceMonitor()

    monitor.record("a", Outcome.SUCCESS, 2, tokens_in=100, tokens_out=40)
    monitor.record("a", Outcome.FAILED, 4)
    monitor.record("a", Outcome.TIMEOUT, 6)
    monitor.record("a", Outcome.CANCELLED, 8)

    stats = monitor.stats("a")

    assert stats.samples == 4
    assert stats.successes == 1
    assert stats.failures == 1
    assert stats.timeouts == 1
    assert stats.cancelled == 1
    assert stats.success_rate == 0.25
    assert stats.mean_latency_seconds == 5
    assert stats.reported_tokens_in == 100
    assert stats.reported_tokens_out == 40


def test_p95_latency():
    monitor = ModelPerformanceMonitor()

    for seconds in range(1, 21):
        monitor.record("a", Outcome.SUCCESS, seconds)

    stats = monitor.stats("a")

    assert stats.mean_latency_seconds == 10.5
    assert stats.p95_latency_seconds == 19


def test_weighted_throughput():
    monitor = ModelPerformanceMonitor()

    monitor.record("a", Outcome.SUCCESS, 2, tokens_out=20)
    monitor.record("a", Outcome.SUCCESS, 3, tokens_out=90)
    monitor.record("a", Outcome.SUCCESS, 100)

    assert monitor.stats("a").output_tokens_per_second == 22


def test_bounded_history():
    monitor = ModelPerformanceMonitor(samples_per_model=2)

    monitor.record("a", Outcome.FAILED, 1)
    monitor.record("a", Outcome.SUCCESS, 2)
    monitor.record("a", Outcome.SUCCESS, 3)

    stats = monitor.stats("a")

    assert stats.samples == 2
    assert stats.failures == 0
    assert stats.mean_latency_seconds == 2.5


def test_model_isolation():
    monitor = ModelPerformanceMonitor()

    monitor.record("a", Outcome.SUCCESS, 1)
    monitor.record("b", Outcome.FAILED, 2)

    assert monitor.stats("a").success_rate == 1
    assert monitor.stats("b").success_rate == 0
    assert len(monitor.list_stats()) == 2


@pytest.mark.parametrize("duration", [
    -1, float("nan"), float("inf"),
    True, "1", None, 1e10,
])
def test_invalid_duration(duration):
    monitor = ModelPerformanceMonitor()

    with pytest.raises(ModelPerformanceError):
        monitor.record("a", Outcome.SUCCESS, duration)


@pytest.mark.parametrize("tokens", [True, -1, "10", 1.5])
def test_invalid_tokens(tokens):
    monitor = ModelPerformanceMonitor()

    with pytest.raises(ModelPerformanceError):
        monitor.record("a", Outcome.SUCCESS, 1, tokens_in=tokens)


@pytest.mark.parametrize("model_id", [None, "", " model"])
def test_invalid_model_id(model_id):
    monitor = ModelPerformanceMonitor()

    with pytest.raises(ModelPerformanceError):
        monitor.record(model_id, Outcome.SUCCESS, 1)


async def test_measure_success():
    now = [100.0]
    monitor = ModelPerformanceMonitor(clock=lambda: now[0])

    expected = ToolResult(
        tool="llm",
        success=True,
        output={"tokens_in": 100, "tokens_out": 40},
    )

    async def execute():
        now[0] += 2
        return expected

    result = await monitor.measure("a", execute)
    stats = monitor.stats("a")

    assert result is expected
    assert stats.successes == 1
    assert stats.mean_latency_seconds == 2
    assert stats.output_tokens_per_second == 20


async def test_reported_tool_failure():
    monitor = ModelPerformanceMonitor()

    async def execute():
        return ToolResult(
            tool="llm", success=False, error="Failed"
        )

    result = await monitor.measure("a", execute)

    assert not result.success
    assert monitor.stats("a").failures == 1


@pytest.mark.parametrize("error,outcome", [
    (RuntimeError("Failed"), "failures"),
    (TimeoutError("Timeout"), "timeouts"),
])
async def test_measure_exception(error, outcome):
    monitor = ModelPerformanceMonitor()

    async def execute():
        raise error

    with pytest.raises(type(error)):
        await monitor.measure("a", execute)

    assert getattr(monitor.stats("a"), outcome) == 1


async def test_measure_cancellation():
    monitor = ModelPerformanceMonitor()

    async def execute():
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await monitor.measure("a", execute)

    assert monitor.stats("a").cancelled == 1


async def test_monitor_capacity_does_not_break_execution():
    monitor = ModelPerformanceMonitor(max_models=1)
    monitor.record("a", Outcome.SUCCESS, 1)

    async def execute():
        return ToolResult(tool="llm", success=True)

    result = await monitor.measure("b", execute)

    assert result.success
    assert monitor.dropped_observations == 1
    assert monitor.stats("b").samples == 0


async def test_invalid_usage_metadata():
    monitor = ModelPerformanceMonitor()

    async def execute():
        return ToolResult(
            tool="llm",
            success=True,
            output={"tokens_in": True, "tokens_out": -1},
        )

    result = await monitor.measure("a", execute)

    assert result.success
    assert monitor.stats("a").reported_tokens_in == 0
    assert monitor.stats("a").reported_tokens_out == 0


async def test_invalid_clock_does_not_break_result():
    now = [100.0]
    monitor = ModelPerformanceMonitor(clock=lambda: now[0])

    async def execute():
        now[0] = 99
        return ToolResult(tool="llm", success=True)

    result = await monitor.measure("a", execute)

    assert result.success
    assert monitor.dropped_observations == 1
