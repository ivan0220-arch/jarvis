import asyncio

import pytest

from dataclasses import replace

from development_manager.execution.testing_resource_monitor import (
    ResourceSample,
    ResourcePerformanceMonitor,
)
from development_manager.execution.testing_resource_budget import (
    ResourceBudget,
    ResourceEvaluator,
)


MB = 1024 ** 2

SAMPLE = ResourceSample(
    2.0, 1.4, 23 * MB, 25 * MB, 31 * MB, 24
)

BUDGET = ResourceBudget(
    3.0, 96 * MB, 32 * MB
)


def test_resource_budget_passed():
    assert ResourceEvaluator.compare(SAMPLE, BUDGET).successful


@pytest.mark.parametrize("changes,reason", [
    ({"cpu_seconds": 4.0}, "CPU budget exceeded"),
    ({"rss_peak": 100 * MB}, "Memory budget exceeded"),
    ({"rss_peak": 60 * MB}, "Memory growth exceeded"),
])
def test_resource_limit(changes, reason):
    sample = replace(SAMPLE, **changes)

    result = ResourceEvaluator.compare(sample, BUDGET)

    assert not result.successful
    assert reason in result.reasons


@pytest.mark.parametrize("changes", [
    {"cpu_seconds": -1},
    {"wall_seconds": float("nan")},
    {"rss_peak": 1},
    {"observations": 0},
])
def test_invalid_resource_sample(changes):
    with pytest.raises(ValueError):
        replace(SAMPLE, **changes)


async def test_real_resource_monitor():
    async def operation():
        await asyncio.sleep(0.1)

    result = await ResourcePerformanceMonitor().measure(
        operation, interval=0.02
    )

    assert result.wall_seconds > 0
    assert result.cpu_seconds >= 0
    assert result.rss_peak >= result.rss_start
    assert result.observations >= 2


async def test_resource_timeout():
    async def operation():
        await asyncio.sleep(10)

    with pytest.raises(TimeoutError):
        await ResourcePerformanceMonitor().measure(
            operation, timeout_seconds=0.01
        )
