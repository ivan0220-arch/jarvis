import time
import math

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from threading import RLock

from development_manager.execution.linux_worker_probe import (
    LinuxWorkerReport,
    LinuxWorkerState,
)


class LinuxWorkerHealthState(StrEnum):
    UNKNOWN = "unknown"
    STALE = "stale"
    READY = "ready"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    UNSAFE = "unsafe"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class LinuxWorkerHealthSnapshot:
    state: LinuxWorkerHealthState
    report: LinuxWorkerReport | None
    checked_at: datetime | None
    last_success_at: datetime | None
    age_seconds: float | None

    @property
    def ready(self):
        return self.state == LinuxWorkerHealthState.READY


class LinuxWorkerHealthMonitor:
    def __init__(self, *, max_age_seconds=60, clock=time.monotonic):
        if (
            type(max_age_seconds) not in (int, float)
            or not 1 <= max_age_seconds <= 600
        ):
            raise ValueError("Invalid health expiration")

        if not callable(clock):
            raise TypeError("Invalid clock")

        self._max_age = max_age_seconds
        self._clock = clock
        self._report = None
        self._observed = None
        self._checked_at = None
        self._last_success_at = None
        self._valid = False
        self._lock = RLock()

    def record(self, report):
        if (
            type(report) is not LinuxWorkerReport
            or type(report.state) is not LinuxWorkerState
        ):
            raise TypeError("Invalid worker report")

        with self._lock:
            now = self._clock()

            if not math.isfinite(now):
                raise ValueError("Invalid health clock")

            self._report = report
            self._observed = now
            self._checked_at = datetime.now(timezone.utc)
            self._valid = True

            if report.ready:
                self._last_success_at = self._checked_at

    def invalidate(self):
        with self._lock:
            self._valid = False

    def snapshot(self):
        with self._lock:
            age = None
            state = LinuxWorkerHealthState.UNKNOWN

            if self._report is not None:
                elapsed = self._clock() - self._observed

                if math.isfinite(elapsed) and elapsed >= 0:
                    age = elapsed

                if (
                    not self._valid
                    or age is None
                    or age >= self._max_age
                ):
                    state = LinuxWorkerHealthState.STALE
                else:
                    state = LinuxWorkerHealthState(
                        self._report.state.value
                    )

            return LinuxWorkerHealthSnapshot(
                state,
                self._report,
                self._checked_at,
                self._last_success_at,
                age,
            )
