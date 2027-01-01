import asyncio
import math
import time

from development_manager.execution.testing_performance import (
    PerformanceSample,
)


class PerformanceMonitor:

    def __init__(self, *, clock=time.perf_counter):
        if not callable(clock):
            raise TypeError("Invalid clock")

        self._clock = clock
        self._lock = asyncio.Lock()

    def _time(self):
        value = self._clock()

        if (
            type(value) not in (int, float)
            or not math.isfinite(value)
        ):
            raise ValueError("Invalid performance clock")

        return value

    async def measure(
        self, operation, *,
        workload_digest,
        source_digest,
        environment_digest,
        platform,
        repeats=5,
        warmup=1,
        timeout_seconds=60,
    ):
        if (
            not callable(operation)
            or type(repeats) is not int
            or not 3 <= repeats <= 30
            or type(warmup) is not int
            or not 0 <= warmup <= 5
            or type(timeout_seconds) not in (int, float)
            or not 0.01 <= timeout_seconds <= 600
        ):
            raise ValueError("Invalid measurement configuration")

        PerformanceSample(
            workload_digest, source_digest,
            environment_digest, platform, (0.0,),
        )

        measurements = []

        async with self._lock:
            previous = None

            for index in range(warmup + repeats):
                start = self._time()

                if previous is not None and start < previous:
                    raise ValueError("Clock moved backwards")

                async with asyncio.timeout(timeout_seconds) as limit:
                    await operation()

                if limit.expired():
                    raise TimeoutError("Benchmark timeout")

                end = self._time()

                if end < start:
                    raise ValueError("Clock moved backwards")

                previous = end

                if index >= warmup:
                    measurements.append(end - start)

        return PerformanceSample(
            workload_digest=workload_digest,
            source_digest=source_digest,
            environment_digest=environment_digest,
            platform=platform,
            measurements=tuple(measurements),
        )
