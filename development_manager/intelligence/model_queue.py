from __future__ import annotations

import asyncio

from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Awaitable, Callable


class ModelQueueError(RuntimeError):
    pass


class ModelQueueFull(ModelQueueError):
    pass


class ModelQueuePriority(IntEnum):
    LOW = 10
    NORMAL = 20
    HIGH = 30
    URGENT = 40


@dataclass(slots=True)
class _QueuedJob:
    sequence: int
    model_id: str
    priority: ModelQueuePriority
    operation: Callable[[], Awaitable[Any]]
    future: asyncio.Future


class ModelQueue:
    def __init__(
        self,
        *,
        max_running: int = 1,
        per_model_limit: int = 1,
        max_pending: int = 100,
    ) -> None:
        for value in (max_running, per_model_limit, max_pending):
            if type(value) is not int or value < 1:
                raise ValueError("Invalid queue limit")

        if per_model_limit > max_running:
            raise ValueError("Invalid per-model limit")

        self._max_running = max_running
        self._per_model_limit = per_model_limit
        self._max_pending = max_pending

        self._pending = []
        self._running = {}
        self._active_by_model = {}

        self._sequence = 0
        self._accepting = True
        self._loop = None

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    @property
    def running_count(self) -> int:
        return len(self._running)

    @property
    def accepting(self) -> bool:
        return self._accepting

    def _check_loop(self):
        loop = asyncio.get_running_loop()

        if self._loop is None:
            self._loop = loop
        elif self._loop is not loop:
            raise ModelQueueError("Queue event loop mismatch")

        return loop

    async def _execute(self, job):
        return await job.operation()

    def _dispatch(self):
        self._pending = [
            job for job in self._pending
            if not job.future.cancelled()
        ]

        if not self._accepting:
            return

        while len(self._running) < self._max_running:
            eligible = [
                job for job in self._pending
                if self._active_by_model.get(job.model_id, 0)
                < self._per_model_limit
            ]

            if not eligible:
                return

            job = min(
                eligible,
                key=lambda item: (-item.priority, item.sequence),
            )

            self._pending.remove(job)

            task = asyncio.create_task(self._execute(job))
            self._running[job.sequence] = task

            self._active_by_model[job.model_id] = (
                self._active_by_model.get(job.model_id, 0) + 1
            )

            task.add_done_callback(
                lambda completed, item=job: self._complete(item, completed)
            )

    def _complete(self, job, task):
        self._running.pop(job.sequence, None)

        remaining = self._active_by_model[job.model_id] - 1

        if remaining:
            self._active_by_model[job.model_id] = remaining
        else:
            self._active_by_model.pop(job.model_id, None)

        if task.cancelled():
            job.future.cancel()
        else:
            error = task.exception()

            if not job.future.done():
                if error is not None:
                    job.future.set_exception(error)
                else:
                    job.future.set_result(task.result())

        self._dispatch()

    async def submit(
        self,
        model_id: str,
        operation: Callable[[], Awaitable[Any]],
        *,
        priority: ModelQueuePriority = ModelQueuePriority.NORMAL,
    ) -> Any:
        loop = self._check_loop()

        if not self._accepting:
            raise ModelQueueError("Model queue is closed")

        if (
            not isinstance(model_id, str)
            or not model_id
            or model_id != model_id.strip()
            or len(model_id) > 256
        ):
            raise ValueError("Invalid model ID")

        if not callable(operation):
            raise ValueError("Invalid model operation")

        if not isinstance(priority, ModelQueuePriority):
            raise ValueError("Invalid model priority")

        if len(self._pending) >= self._max_pending:
            raise ModelQueueFull("Model queue capacity exceeded")

        self._sequence += 1

        job = _QueuedJob(
            sequence=self._sequence,
            model_id=model_id,
            priority=priority,
            operation=operation,
            future=loop.create_future(),
        )

        self._pending.append(job)
        self._dispatch()

        try:
            return await job.future

        except asyncio.CancelledError:
            if job.future.done() and not job.future.cancelled():
                job.future.exception()

            job.future.cancel()

            if job in self._pending:
                self._pending.remove(job)

            running = self._running.get(job.sequence)

            if running is not None:
                running.cancel()

            self._dispatch()
            raise

    async def close(self, *, cancel_running: bool = False):
        self._check_loop()

        if type(cancel_running) is not bool:
            raise ValueError("Invalid cancellation policy")

        self._accepting = False

        pending = self._pending
        self._pending = []

        for job in pending:
            if not job.future.done():
                job.future.set_exception(
                    ModelQueueError("Model queue closed")
                )

        running = tuple(self._running.values())

        if cancel_running:
            for task in running:
                task.cancel()

        if running:
            await asyncio.shield(
                asyncio.gather(*running, return_exceptions=True)
            )
