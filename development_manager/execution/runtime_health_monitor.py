from __future__ import annotations

import asyncio
import math

from dataclasses import dataclass
from enum import StrEnum

from development_manager.execution.runtime_health import (
    RuntimeHealthProbe,
    RuntimeHealthReport,
    RuntimeHealthState,
)


class HealthFailure(StrEnum):
    STARTUP_TIMEOUT = "startup_timeout"
    READINESS_LOST = "readiness_lost"


@dataclass(frozen=True, slots=True)
class RuntimeHealthPolicy:
    startup_timeout: float = 30.0
    check_interval: float = 2.0
    max_consecutive_failures: int = 3

    def __post_init__(self):
        for value in (self.startup_timeout, self.check_interval):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0.01 <= value <= 300
            ):
                raise ValueError("Invalid health timing")

        if (
            type(self.max_consecutive_failures) is not int
            or not 1 <= self.max_consecutive_failures <= 100
        ):
            raise ValueError("Invalid health failure limit")


class RuntimeHealthMonitor:
    def __init__(self, probe, policy=None):
        if type(probe) is not RuntimeHealthProbe:
            raise TypeError("Invalid health probe")

        if policy is not None and type(policy) is not RuntimeHealthPolicy:
            raise TypeError("Invalid health policy")

        self._probe = probe
        self._policy = (
            RuntimeHealthPolicy() if policy is None else policy
        )

        self.latest = None


    def bind_instance(self, instance_id, *, health_token=None):
        self._probe.bind_instance(
            instance_id, health_token=health_token
        )
        self.latest = None

    async def _check(self):
        try:
            result = await self._probe.check()

            if type(result) is RuntimeHealthReport:
                return result

        except Exception:
            pass

        return RuntimeHealthReport(
            RuntimeHealthState.INVALID,
            live=False,
            ready=False,
        )

    async def wait_for_failure(self):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._policy.startup_timeout

        self.latest = None
        started = False
        failures = 0

        while True:
            if not started:
                remaining = deadline - loop.time()

                if remaining <= 0:
                    return HealthFailure.STARTUP_TIMEOUT

                try:
                    async with asyncio.timeout(remaining):
                        self.latest = await self._check()

                except TimeoutError:
                    return HealthFailure.STARTUP_TIMEOUT

            else:
                self.latest = await self._check()

            ready = (
                self.latest.state == RuntimeHealthState.READY
                and self.latest.live is True
                and self.latest.ready is True
            )

            if ready:
                started = True
                failures = 0

            elif started:
                failures += 1

                if failures >= self._policy.max_consecutive_failures:
                    return HealthFailure.READINESS_LOST

            delay = self._policy.check_interval

            if not started:
                delay = min(
                    delay,
                    max(0, deadline - loop.time()),
                )

            await asyncio.sleep(delay)
