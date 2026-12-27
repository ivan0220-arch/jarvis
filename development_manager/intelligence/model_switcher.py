from __future__ import annotations

import asyncio

from contextlib import asynccontextmanager, AsyncExitStack

from development_manager.intelligence.model_selection import ModelSelection
from development_manager.intelligence.model_runtime import (
    ModelRuntimeManager,
    ModelRuntimeStatus,
    ModelRuntimeState,
    ModelRuntimeError,
)


class ModelSwitchError(RuntimeError):
    pass


class ModelSwitcher:
    def __init__(self, runtime: ModelRuntimeManager):
        self._runtime = runtime
        self._active: ModelSelection | None = None
        self._cleanup_required: str | None = None
        self._lock = asyncio.Lock()

    @property
    def active_model_id(self) -> str | None:
        return self._active.model_id if self._active else None

    @property
    def cleanup_required(self) -> str | None:
        return self._cleanup_required

    async def _load(self, selection):
        try:
            result = await self._runtime.load(selection)

        except (Exception, asyncio.CancelledError):
            if self._runtime.get_status(selection.model_id).state == ModelRuntimeState.FAILED:
                self._cleanup_required = selection.model_id
            raise

        self._active = selection
        return result

    async def _unload_active(self):
        if self._active is None:
            return

        mid = self._active.model_id

        try:
            await self._runtime.unload(mid)

        except (Exception, asyncio.CancelledError):
            if self._runtime.get_status(mid).state == ModelRuntimeState.FAILED:
                self._active = None
                self._cleanup_required = mid
            raise

        self._active = None

    async def _cleanup(self):
        if self._cleanup_required is not None:
            await self._runtime.unload(self._cleanup_required)
            self._cleanup_required = None

    async def switch(
        self, selection: ModelSelection,
    ) -> ModelRuntimeStatus:
        async with self._lock:
            if self._cleanup_required is not None:
                raise ModelSwitchError("Runtime cleanup required")

            self._runtime.validate_selection(selection)

            previous = self._active
            current = self._runtime.get_status(selection.model_id)

            if previous == selection:
                if current.state != ModelRuntimeState.LOADED:
                    raise ModelSwitchError("Active model state changed")
                return current

            same_model = (
                previous is not None
                and previous.model_id == selection.model_id
            )

            if not same_model and current.state != ModelRuntimeState.UNLOADED:
                raise ModelSwitchError("Target runtime is not unloaded")

            try:
                await self._unload_active()
            except ModelRuntimeError:
                raise ModelSwitchError(
                    "Cannot unload active model"
                ) from None

            try:
                return await self._load(selection)

            except ModelRuntimeError:
                try:
                    await self._cleanup()
                except ModelRuntimeError:
                    raise ModelSwitchError(
                        "Target cleanup failed"
                    ) from None

                if previous is not None:
                    try:
                        await self._load(previous)
                    except ModelRuntimeError:
                        raise ModelSwitchError(
                            "Model rollback failed"
                        ) from None

                    raise ModelSwitchError(
                        "Switch failed; previous model restored"
                    ) from None

                raise ModelSwitchError("Model activation failed") from None

    async def cleanup(self) -> None:
        async with self._lock:
            await self._cleanup()

    async def deactivate(self) -> None:
        async with self._lock:
            await self._unload_active()

    @asynccontextmanager
    async def acquire(self):
        async with AsyncExitStack() as stack:
            async with self._lock:
                if self._active is None:
                    raise ModelSwitchError("No active model")

                adapter = await stack.enter_async_context(
                    self._runtime.acquire(self._active.model_id)
                )

            yield adapter
