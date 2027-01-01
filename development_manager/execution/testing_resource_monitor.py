import asyncio
import time

from dataclasses import dataclass

import psutil


@dataclass(frozen=True, slots=True)
class ResourceSample:
    wall_seconds: float
    cpu_seconds: float
    rss_start: int
    rss_end: int
    rss_peak: int
    observations: int

    def __post_init__(self):
        for value in (self.wall_seconds, self.cpu_seconds):
            if type(value) not in (int, float) or not 0 <= value <= 1e9:
                raise ValueError("Invalid resource timing")

        for value in (self.rss_start, self.rss_end, self.rss_peak):
            if type(value) is not int or value < 0:
                raise ValueError("Invalid memory measurement")

        if self.rss_peak < max(self.rss_start, self.rss_end):
            raise ValueError("Invalid memory peak")

        if type(self.observations) is not int or self.observations < 2:
            raise ValueError("Insufficient resource observations")

    @property
    def rss_growth(self):
        return max(0, self.rss_peak - self.rss_start)


class ResourcePerformanceMonitor:

    def __init__(self):
        self._process = psutil.Process()
        self._lock = asyncio.Lock()

    def _cpu_seconds(self):
        times = self._process.cpu_times()
        return times.user + times.system

    def _rss(self):
        return self._process.memory_info().rss

    async def measure(
        self, operation, *,
        interval=0.05, timeout_seconds=60,
    ):
        if (
            not callable(operation)
            or type(interval) not in (int, float)
            or not 0.02 <= interval <= 1
            or type(timeout_seconds) not in (int, float)
            or not 0.01 <= timeout_seconds <= 600
        ):
            raise ValueError("Invalid resource monitoring policy")

        async with self._lock:
            start = time.perf_counter()
            cpu_start = self._cpu_seconds()
            rss_start = self._rss()

            peak = rss_start
            observations = 1

            async def observe():
                nonlocal peak, observations

                while True:
                    await asyncio.sleep(interval)

                    peak = max(peak, self._rss())
                    observations += 1

            observer = asyncio.create_task(observe())

            try:
                async with asyncio.timeout(timeout_seconds) as limit:
                    await operation()

                if limit.expired():
                    raise TimeoutError("Resource benchmark timeout")

                rss_end = self._rss()
                cpu_end = self._cpu_seconds()
                end = time.perf_counter()

            finally:
                observer.cancel()

                result = await asyncio.gather(
                    observer, return_exceptions=True
                )

                if isinstance(result[0], Exception):
                    raise result[0]

            return ResourceSample(
                wall_seconds=end - start,
                cpu_seconds=cpu_end - cpu_start,
                rss_start=rss_start,
                rss_end=rss_end,
                rss_peak=max(peak, rss_end),
                observations=observations + 1,
            )
