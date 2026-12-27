from __future__ import annotations

import asyncio
import math
import time

from collections import deque
from dataclasses import dataclass
from enum import StrEnum
from threading import RLock

from development_manager.core.tool import ToolResult


class PerformanceOutcome(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"


class ModelPerformanceError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PerformanceSample:
    outcome: PerformanceOutcome
    duration_seconds: float
    tokens_in: int | None = None
    tokens_out: int | None = None


@dataclass(frozen=True, slots=True)
class ModelPerformanceStats:
    model_id: str
    samples: int
    successes: int
    failures: int
    cancelled: int
    timeouts: int
    mean_latency_seconds: float | None
    p95_latency_seconds: float | None
    reported_tokens_in: int
    reported_tokens_out: int
    output_tokens_per_second: float | None

    @property
    def success_rate(self) -> float | None:
        if not self.samples:
            return None

        return self.successes / self.samples


class ModelPerformanceMonitor:
    def __init__(
        self,
        *,
        max_models: int = 128,
        samples_per_model: int = 1000,
        clock=time.monotonic,
    ):
        for value in (max_models, samples_per_model):
            if type(value) is not int or value < 1:
                raise ValueError("Invalid performance limit")

        if not callable(clock):
            raise ValueError("Invalid performance clock")

        self._max_models = max_models
        self._sample_limit = samples_per_model
        self._clock = clock
        self._samples = {}
        self._dropped = 0
        self._lock = RLock()

    @staticmethod
    def _validate_model_id(model_id):
        if (
            not isinstance(model_id, str)
            or not model_id
            or model_id != model_id.strip()
            or len(model_id) > 256
        ):
            raise ModelPerformanceError("Invalid model ID")

    def record(
        self,
        model_id: str,
        outcome: PerformanceOutcome,
        duration_seconds: float,
        *,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
    ):
        self._validate_model_id(model_id)

        if not isinstance(outcome, PerformanceOutcome):
            raise ModelPerformanceError("Invalid outcome")

        if (
            isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, (int, float))
            or not 0 <= duration_seconds <= 1e9
            or not math.isfinite(duration_seconds)
        ):
            raise ModelPerformanceError("Invalid duration")

        for value in (tokens_in, tokens_out):
            if value is not None and (
                type(value) is not int or value < 0
            ):
                raise ModelPerformanceError("Invalid token count")

        sample = PerformanceSample(
            outcome, float(duration_seconds), tokens_in, tokens_out
        )

        with self._lock:
            if model_id not in self._samples:
                if len(self._samples) >= self._max_models:
                    raise ModelPerformanceError("Performance capacity exceeded")

                self._samples[model_id] = deque(maxlen=self._sample_limit)

            self._samples[model_id].append(sample)

        return sample

    @property
    def dropped_observations(self) -> int:
        with self._lock:
            return self._dropped

    def stats(self, model_id: str) -> ModelPerformanceStats:
        self._validate_model_id(model_id)

        with self._lock:
            samples = tuple(self._samples.get(model_id, ()))

        count = len(samples)

        durations = sorted(
            item.duration_seconds for item in samples
        )

        successful = [
            item for item in samples
            if item.outcome == PerformanceOutcome.SUCCESS
        ]

        measured = [
            item for item in successful
            if item.tokens_out is not None
            and item.duration_seconds > 0
        ]

        measured_time = sum(
            item.duration_seconds for item in measured
        )

        speed = (
            sum(item.tokens_out for item in measured) / measured_time
            if measured_time > 0
            else None
        )

        return ModelPerformanceStats(
            model_id=model_id,
            samples=count,
            successes=len(successful),
            failures=sum(
                x.outcome == PerformanceOutcome.FAILED
                for x in samples
            ),
            cancelled=sum(
                x.outcome == PerformanceOutcome.CANCELLED
                for x in samples
            ),
            timeouts=sum(
                x.outcome == PerformanceOutcome.TIMEOUT
                for x in samples
            ),
            mean_latency_seconds=sum(durations) / count if count else None,
            p95_latency_seconds=durations[math.ceil(count * 0.95) - 1]
            if count else None,
            reported_tokens_in=sum(x.tokens_in or 0 for x in samples),
            reported_tokens_out=sum(x.tokens_out or 0 for x in samples),
            output_tokens_per_second=speed,
        )

    def list_stats(self) -> tuple[ModelPerformanceStats, ...]:
        with self._lock:
            ids = sorted(self._samples)

        return tuple(self.stats(model_id) for model_id in ids)

    def _observe(self, model_id, outcome, start, **usage):
        try:
            self.record(
                model_id,
                outcome,
                self._clock() - start,
                **usage,
            )
        except Exception:
            with self._lock:
                self._dropped += 1

    async def measure(self, model_id: str, operation):
        self._validate_model_id(model_id)

        if not callable(operation):
            raise ModelPerformanceError("Invalid operation")

        start = self._clock()

        try:
            result = await operation()

        except asyncio.CancelledError:
            self._observe(model_id, PerformanceOutcome.CANCELLED, start)
            raise

        except TimeoutError:
            self._observe(model_id, PerformanceOutcome.TIMEOUT, start)
            raise

        except Exception:
            self._observe(model_id, PerformanceOutcome.FAILED, start)
            raise

        success = (
            isinstance(result, ToolResult)
            and result.success is True
        )

        output = result.output if success else None
        usage = {}

        if isinstance(output, dict):
            for key in ("tokens_in", "tokens_out"):
                value = output.get(key)
                if type(value) is int and value >= 0:
                    usage[key] = value

        self._observe(
            model_id,
            PerformanceOutcome.SUCCESS if success else PerformanceOutcome.FAILED,
            start,
            **usage,
        )

        return result
