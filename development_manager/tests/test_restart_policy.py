import pytest

from development_manager.execution.restart_policy import (
    RestartPolicy,
    RestartController,
    RestartAction as Action,
)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def test_normal_exit():
    controller = RestartController()

    result = controller.record_exit(0, 5)

    assert result.action == Action.STOP
    assert result.delay == 0


def test_requested_stop():
    controller = RestartController()

    result = controller.record_exit(
        -1, 5, requested_stop=True
    )

    assert result.action == Action.STOP


def test_backoff_and_lockout():
    controller = RestartController()

    first = controller.record_exit(1, 2)
    second = controller.record_exit(1, 2)
    third = controller.record_exit(1, 2)

    assert first.action == Action.RESTART
    assert first.delay == 3

    assert second.action == Action.RESTART
    assert second.delay == 6

    assert third.action == Action.LOCKED_OUT


def test_stable_uptime_resets_failures():
    controller = RestartController()

    controller.record_exit(1, 2)
    controller.record_exit(1, 2)

    result = controller.record_exit(1, 60)

    assert result.action == Action.RESTART
    assert result.consecutive_failures == 0
    assert result.delay == 3


def test_rolling_restart_limit():
    clock = Clock()

    controller = RestartController(
        RestartPolicy(max_restarts=2),
        clock=clock,
    )

    assert controller.record_exit(1, 60).action == Action.RESTART

    clock.advance(60)

    assert controller.record_exit(1, 60).action == Action.RESTART

    clock.advance(60)

    assert controller.record_exit(1, 60).action == Action.LOCKED_OUT


def test_restart_window_expires():
    clock = Clock()

    controller = RestartController(
        RestartPolicy(max_restarts=1),
        clock=clock,
    )

    controller.record_exit(1, 60)
    clock.advance(300)

    result = controller.record_exit(1, 60)

    assert result.action == Action.RESTART
    assert result.recent_restarts == 1


def test_maximum_backoff():
    controller = RestartController(
        RestartPolicy(
            max_consecutive_failures=10,
            max_delay=5,
        )
    )

    controller.record_exit(1, 2)

    assert controller.record_exit(1, 2).delay == 5
    assert controller.record_exit(1, 2).delay == 5


def test_lockout_remains_after_window():
    clock = Clock()

    controller = RestartController(
        RestartPolicy(max_restarts=1),
        clock=clock,
    )

    controller.record_exit(1, 60)
    controller.record_exit(1, 60)

    clock.advance(1000)

    assert controller.record_exit(1, 60).action == Action.LOCKED_OUT


def test_clock_moves_backwards():
    clock = Clock()
    controller = RestartController(clock=clock)

    clock.advance(10)
    controller.record_exit(1, 60)

    clock.advance(-5)

    with pytest.raises(ValueError):
        controller.record_exit(1, 60)


@pytest.mark.parametrize("options", [
    {"max_consecutive_failures": True},
    {"max_consecutive_failures": 0},
    {"max_restarts": 101},
    {"restart_window": -1},
    {"stable_uptime": float("inf")},
    {"initial_delay": float("nan")},
    {"initial_delay": 40, "max_delay": 30},
])
def test_invalid_policy(options):
    with pytest.raises(ValueError):
        RestartPolicy(**options)


@pytest.mark.parametrize("exit_code,uptime,stop", [
    (True, 1, False),
    ("1", 1, False),
    (1, -1, False),
    (1, float("inf"), False),
    (1, float("nan"), False),
    (1, 1, "yes"),
])
def test_invalid_exit(exit_code, uptime, stop):
    controller = RestartController()

    with pytest.raises(ValueError):
        controller.record_exit(
            exit_code,
            uptime,
            requested_stop=stop,
        )
