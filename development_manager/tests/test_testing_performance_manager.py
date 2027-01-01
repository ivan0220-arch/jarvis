import asyncio

import pytest

from development_manager.execution.testing_performance_manager import (
    PerformanceTestManager,
)
from development_manager.execution.testing_performance_monitor import PerformanceMonitor
from development_manager.execution.testing_performance_budget import (
    PerformanceState as State,
)
from development_manager.execution.testing_resource_budget import ResourceBudget
from development_manager.tests.test_testing_performance import CONFIG
from development_manager.tests.test_testing_performance_budget import sample
from development_manager.tests.test_testing_performance_store import (
    env as baseline_env,
    register,
)


MB = 1024 ** 2

BUDGET = ResourceBudget(
    10, 1024 * MB, 128 * MB
)


async def operation():
    await asyncio.sleep(0.01)


async def test_real_performance_check(baseline_env):
    store, _, _ = baseline_env
    digest = register(baseline_env)

    report = await PerformanceTestManager(store).run(
        digest, operation, **CONFIG,
        resource_budget=BUDGET,
        repeats=3,
        warmup=0,
    )

    assert report.successful
    assert report.performance_result.state == State.PASSED
    assert report.resource_result.successful


async def test_resource_failure(baseline_env):
    store, _, _ = baseline_env
    digest = register(baseline_env)

    report = await PerformanceTestManager(store).run(
        digest, operation, **CONFIG,
        resource_budget=ResourceBudget(10, 1, 1),
        repeats=3,
        warmup=0,
    )

    assert not report.successful
    assert "Memory budget exceeded" in report.resource_result.reasons


async def test_performance_failure(baseline_env, monkeypatch):
    store, _, _ = baseline_env
    digest = register(baseline_env)

    async def slow_measurement(*args, **kwargs):
        return sample((1.5, 1.5, 1.5))

    monkeypatch.setattr(PerformanceMonitor, "measure", slow_measurement)

    report = await PerformanceTestManager(store).run(
        digest, operation, **CONFIG,
        resource_budget=BUDGET,
    )

    assert not report.successful
    assert report.performance_result.state == State.REGRESSION


async def test_incompatible_environment(baseline_env):
    store, _, _ = baseline_env
    digest = register(baseline_env)

    config = dict(CONFIG, environment_digest="d" * 64)

    with pytest.raises(ValueError):
        await PerformanceTestManager(store).run(
            digest, operation, **config,
            resource_budget=BUDGET,
        )


async def test_missing_baseline(baseline_env):
    store, _, _ = baseline_env

    with pytest.raises(RuntimeError):
        await PerformanceTestManager(store).run(
            "0" * 64, operation, **CONFIG,
            resource_budget=BUDGET,
        )
