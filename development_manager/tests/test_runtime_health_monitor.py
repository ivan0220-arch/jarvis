import asyncio

import pytest

from development_manager.execution.runtime_health import (
    RuntimeHealthProbe,
    RuntimeHealthReport,
    RuntimeHealthState as State,
)

from development_manager.execution.runtime_health_monitor import (
    RuntimeHealthMonitor,
    RuntimeHealthPolicy,
    HealthFailure,
)


READY = RuntimeHealthReport(State.READY, True, True)
NOT_READY = RuntimeHealthReport(State.NOT_READY, True, False)


def make_monitor(
    results, *,
    startup_timeout=0.4,
    failures=3,
):
    probe = RuntimeHealthProbe(1)
    calls = []

    async def check():
        index = min(len(calls), len(results) - 1)
        result = results[index]
        calls.append(result)

        if isinstance(result, Exception):
            raise result

        return result

    probe.check = check

    monitor = RuntimeHealthMonitor(
        probe,
        RuntimeHealthPolicy(
            startup_timeout=startup_timeout,
            check_interval=0.01,
            max_consecutive_failures=failures,
        ),
    )

    return monitor, calls


async def test_startup_timeout():
    monitor, _ = make_monitor(
        [NOT_READY], startup_timeout=0.05
    )

    assert (
        await monitor.wait_for_failure()
        == HealthFailure.STARTUP_TIMEOUT
    )


async def test_delayed_startup():
    monitor, calls = make_monitor([
        NOT_READY, NOT_READY, READY,
        NOT_READY, NOT_READY, NOT_READY,
    ])

    assert (
        await monitor.wait_for_failure()
        == HealthFailure.READINESS_LOST
    )

    assert len(calls) == 6


async def test_temporary_failure_resets():
    monitor, calls = make_monitor([
        READY, NOT_READY, NOT_READY,
        READY, NOT_READY, NOT_READY, NOT_READY,
    ])

    assert (
        await monitor.wait_for_failure()
        == HealthFailure.READINESS_LOST
    )

    assert len(calls) == 7


async def test_failure_threshold():
    monitor, calls = make_monitor(
        [READY, NOT_READY], failures=1
    )

    assert (
        await monitor.wait_for_failure()
        == HealthFailure.READINESS_LOST
    )

    assert len(calls) == 2


async def test_invalid_probe_response():
    monitor, _ = make_monitor(
        [None], startup_timeout=0.05
    )

    assert (
        await monitor.wait_for_failure()
        == HealthFailure.STARTUP_TIMEOUT
    )


async def test_probe_exception():
    monitor, _ = make_monitor(
        [RuntimeError("Probe unavailable")],
        startup_timeout=0.05,
    )

    assert (
        await monitor.wait_for_failure()
        == HealthFailure.STARTUP_TIMEOUT
    )


async def test_hanging_probe_times_out():
    monitor, _ = make_monitor(
        [READY], startup_timeout=0.05
    )

    async def hang():
        await asyncio.Future()

    monitor._probe.check = hang

    assert (
        await monitor.wait_for_failure()
        == HealthFailure.STARTUP_TIMEOUT
    )


async def test_monitor_cancellation():
    monitor, calls = make_monitor([READY])

    task = asyncio.create_task(
        monitor.wait_for_failure()
    )

    try:
        async with asyncio.timeout(5):
            while not calls:
                await asyncio.sleep(0.01)

    finally:
        task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize("options", [
    {"startup_timeout": 0},
    {"check_interval": -1},
    {"max_consecutive_failures": 0},
    {"max_consecutive_failures": True},
])
def test_invalid_health_policy(options):
    with pytest.raises(ValueError):
        RuntimeHealthPolicy(**options)
