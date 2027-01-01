import pytest

from development_manager.execution.linux_worker_probe import (
    LinuxWorkerReport,
    LinuxWorkerState,
)
from development_manager.execution.linux_worker_health_monitor import (
    LinuxWorkerHealthMonitor,
    LinuxWorkerHealthState as State,
)


def test_initial_state():
    monitor = LinuxWorkerHealthMonitor()
    result = monitor.snapshot()

    assert result.state == State.UNKNOWN
    assert not result.ready
    assert result.checked_at is None


@pytest.mark.parametrize("state", list(LinuxWorkerState))
def test_worker_states(state):
    monitor = LinuxWorkerHealthMonitor()
    monitor.record(LinuxWorkerReport(state))

    result = monitor.snapshot()

    assert result.state.value == state.value
    assert result.ready == (state == LinuxWorkerState.READY)


def test_expiration():
    now = [100.0]

    monitor = LinuxWorkerHealthMonitor(
        max_age_seconds=60,
        clock=lambda: now[0],
    )

    monitor.record(LinuxWorkerReport(LinuxWorkerState.READY))

    now[0] += 59
    assert monitor.snapshot().ready

    now[0] += 1
    assert monitor.snapshot().state == State.STALE
    assert not monitor.snapshot().ready


def test_invalidation():
    monitor = LinuxWorkerHealthMonitor()
    monitor.record(LinuxWorkerReport(LinuxWorkerState.READY))

    monitor.invalidate()

    assert monitor.snapshot().state == State.STALE
    assert not monitor.snapshot().ready


def test_last_success_preserved():
    monitor = LinuxWorkerHealthMonitor()
    monitor.record(LinuxWorkerReport(LinuxWorkerState.READY))

    previous = monitor.snapshot().last_success_at

    monitor.record(
        LinuxWorkerReport(LinuxWorkerState.UNAVAILABLE)
    )

    result = monitor.snapshot()

    assert result.state == State.UNAVAILABLE
    assert result.last_success_at == previous
    assert not result.ready


def test_backwards_clock():
    now = [100.0]
    monitor = LinuxWorkerHealthMonitor(clock=lambda: now[0])

    monitor.record(LinuxWorkerReport(LinuxWorkerState.READY))

    now[0] -= 1

    assert monitor.snapshot().state == State.STALE


@pytest.mark.parametrize("report", [
    None,
    {},
    LinuxWorkerReport("ready"),
])
def test_invalid_report(report):
    monitor = LinuxWorkerHealthMonitor()

    with pytest.raises(TypeError):
        monitor.record(report)
