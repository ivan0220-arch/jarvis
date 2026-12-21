import asyncio
import logging
from pathlib import Path
from typing import Callable, Awaitable

from development_manager.tools.scheduler_tool import (
    get_due_tasks,
    mark_task_done,
    mark_task_failed,
)
from development_manager.core.secret_masker import mask_secrets

logger = logging.getLogger("jarvis.scheduler")


class SchedulerService:
    """Фоновый сервис, который проверяет задачи и выполняет их."""

    def __init__(
        self,
        jarvis_engine,
        db_path: Path | str,
        check_interval: int = 30,
        on_task_done: Callable[[dict, str], Awaitable[None]] | None = None,
    ) -> None:
        self.jarvis = jarvis_engine
        self.db_path = db_path
        self.check_interval = check_interval
        self._on_task_done = on_task_done
        self._task = None
        self._running = False

    async def start(self):
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("SchedulerService started")

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("SchedulerService stopped")

    async def _loop(self):
        while self._running:
            try:
                await self._check_and_run()
            except Exception as e:
                logger.exception(f"Scheduler error: {e}")
            await asyncio.sleep(self.check_interval)

    async def _check_and_run(self):
        due = get_due_tasks(self.db_path)

        for task in due:
            task_id = task["task_id"]
            logger.info("Executing scheduled task #%s", task_id)

            try:
                outcome = await self.jarvis.async_process_command_result(
                    task["command"]
                )

                if not outcome.success:
                    mark_task_failed(self.db_path, task_id)

                    logger.warning(
                        "Task #%s failed: %s",
                        task_id,
                        mask_secrets(str(outcome.error or outcome.response)),
                    )
                    continue

                response = outcome.response

                mark_task_done(self.db_path, task_id)

                print(f"[Scheduler] Task #{task_id}: {response}")

                if self._on_task_done is not None:
                    try:
                        await self._on_task_done(task, str(response))
                    except Exception:
                        logger.exception("on_task_done callback failed")

            except Exception as error:
                logger.error(
                    "Task #%s failed: %s",
                    task_id,
                    mask_secrets(str(error)),
                )

                mark_task_failed(self.db_path, task_id)
