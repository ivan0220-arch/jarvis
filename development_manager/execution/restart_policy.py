from __future__ import annotations

import math
import time

from collections import deque
from dataclasses import dataclass
from enum import StrEnum
from threading import RLock


class RestartAction(StrEnum):
    RESTART = "restart"
    STOP = "stop"
    LOCKED_OUT = "locked_out"


@dataclass(frozen=True, slots=True)
class RestartPolicy:
    max_consecutive_failures: int = 3
    max_restarts: int = 5
    restart_window: float = 300.0
    stable_uptime: float = 60.0
    initial_delay: float = 3.0
    max_delay: float = 30.0

    def __post_init__(self):
        for value in (
            self.max_consecutive_failures,
            self.max_restarts,
        ):
            if type(value) is not int or not 1 <= value <= 100:
                raise ValueError("Invalid restart limit")

        for value in (
            self.restart_window,
            self.stable_uptime,
            self.initial_delay,
            self.max_delay,
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError("Invalid restart timing")

        if self.initial_delay > self.max_delay:
            raise ValueError("Invalid restart delay range")


@dataclass(frozen=True, slots=True)
class RestartDecision:
    action: RestartAction
    delay: float
    consecutive_failures: int
    recent_restarts: int


class RestartController:
    def __init__(self, policy=None, *, clock=time.monotonic):
        self._policy = RestartPolicy() if policy is None else policy

        if type(self._policy) is not RestartPolicy:
            raise TypeError("Invalid restart policy")

        if not callable(clock):
            raise TypeError("Invalid clock")

        self._clock = clock
        self._restarts = deque()
        self._failures = 0
        self._terminal = None
        self._last_time = None
        self._lock = RLock()

    def record_exit(self, exit_code, uptime, *, requested_stop=False):
        if type(exit_code) is not int or type(requested_stop) is not bool:
            raise ValueError("Invalid exit status")

        if (
            isinstance(uptime, bool)
            or not isinstance(uptime, (int, float))
            or not math.isfinite(uptime)
            or uptime < 0
        ):
            raise ValueError("Invalid uptime")

        with self._lock:
            now = self._clock()

            if not math.isfinite(now):
                raise ValueError("Invalid clock")

            if self._last_time is not None and now < self._last_time:
                raise ValueError("Clock moved backwards")

            self._last_time = now

            while self._restarts and (
                now - self._restarts[0] >= self._policy.restart_window
            ):
                self._restarts.popleft()

            if self._terminal is not None:
                return self._decision(self._terminal)

            if requested_stop or exit_code == 0:
                self._terminal = RestartAction.STOP
                return self._decision(self._terminal)

            if uptime >= self._policy.stable_uptime:
                self._failures = 0
            else:
                self._failures += 1

            if (
                self._failures >= self._policy.max_consecutive_failures
                or len(self._restarts) >= self._policy.max_restarts
            ):
                self._terminal = RestartAction.LOCKED_OUT
                return self._decision(self._terminal)

            delay = min(
                self._policy.max_delay,
                self._policy.initial_delay
                * (2 ** min(max(self._failures - 1, 0), 16)),
            )

            self._restarts.append(now)

            return self._decision(RestartAction.RESTART, delay)

    def _decision(self, action, delay=0.0):
        return RestartDecision(
            action=action,
            delay=delay,
            consecutive_failures=self._failures,
            recent_restarts=len(self._restarts),
        )
