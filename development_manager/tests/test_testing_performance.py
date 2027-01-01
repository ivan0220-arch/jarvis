import asyncio
import pytest

from development_manager.execution.testing_performance import PerformanceSample
from development_manager.execution.testing_performance_monitor import PerformanceMonitor
from development_manager.execution.testing_profiles import TestPlatform as Platform

CONFIG = {
    "workload_digest": "a" * 64,
    "source_digest": "b" * 64,
    "environment_digest": "c" * 64,
    "platform": Platform.WINDOWS,
}


async def test_measurement():
    times = iter((0, 5, 5, 6, 6, 9, 9, 11))
    monitor = PerformanceMonitor(clock=lambda: next(times))
    calls = []

    async def operation():
        calls.append(True)

    sample = await monitor.measure(
        operation, **CONFIG, repeats=3, warmup=1
    )

    assert len(calls) == 4
    assert sample.measurements == (1, 3, 2)
    assert sample.minimum_seconds == 1
    assert sample.maximum_seconds == 3
    assert sample.median_seconds == 2


async def test_backwards_clock():
    times = iter((2, 1))
    monitor = PerformanceMonitor(clock=lambda: next(times))

    async def operation():
        pass

    with pytest.raises(ValueError):
        await monitor.measure(operation, **CONFIG)


async def test_timeout():
    monitor = PerformanceMonitor()

    async def operation():
        await asyncio.sleep(10)

    with pytest.raises(TimeoutError):
        await monitor.measure(
            operation, **CONFIG, timeout_seconds=0.01
        )


async def test_operation_failure():
    async def operation():
        raise RuntimeError("Benchmark failed")

    with pytest.raises(RuntimeError):
        await PerformanceMonitor().measure(operation, **CONFIG)


@pytest.mark.parametrize("value", [
    -1, True, float("nan"), float("inf"), "1",
])
def test_invalid_measurement(value):
    with pytest.raises(ValueError):
        PerformanceSample(**CONFIG, measurements=(value,))


async def test_invalid_identity():
    calls = []

    async def operation():
        calls.append(True)

    config = dict(CONFIG, workload_digest="invalid")

    with pytest.raises(ValueError):
        await PerformanceMonitor().measure(operation, **config)

    assert not calls


async def test_serial_measurements():
    monitor = PerformanceMonitor()
    active = 0

    async def operation():
        nonlocal active

        active += 1
        try:
            assert active == 1
            await asyncio.sleep(0.01)
        finally:
            active -= 1

    results = await asyncio.gather(
        monitor.measure(operation, **CONFIG, repeats=3, warmup=0),
        monitor.measure(operation, **CONFIG, repeats=3, warmup=0),
    )

    assert len(results) == 2
    assert all(len(item.measurements) == 3 for item in results)
