import asyncio

import pytest

from development_manager.core.application import Application
from development_manager.core.tool import ToolRegistry, ToolRequest

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerResult,
    LinuxWorkerJobState,
    MAX_PAYLOAD,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
)
from development_manager.execution.linux_worker_runtime import (
    LinuxWorkerRuntime,
)
from development_manager.execution.linux_worker_component import (
    LinuxWorkerComponent,
)
from development_manager.execution.linux_worker_service import (
    LinuxWorkerService,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.tools.linux_syntax_check import (
    LinuxSyntaxCheckTool,
)


@pytest.fixture
def env(tmp_path):
    store = LinuxWorkerQueueStore(
        tmp_path / "queue.sqlite3", create=True
    )

    runtime = LinuxWorkerRuntime(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
        poll_interval=0.05,
    )

    component = LinuxWorkerComponent(runtime)

    app = Application()
    app.registry.register(component)

    tools = ToolRegistry()
    tools.register(
        LinuxSyntaxCheckTool(component, wait_seconds=0.3)
    )

    return app, tools, store


async def run(tools, **args):
    return await tools.execute(
        ToolRequest("linux_syntax_check", args)
    )


@pytest.mark.parametrize("valid", [True, False])
async def test_syntax_result(env, monkeypatch, valid):
    app, tools, store = env

    async def execute(self, job):
        return LinuxWorkerResult(
            job.job_id,
            job.digest,
            LinuxWorkerJobState.PASSED if valid
            else LinuxWorkerJobState.FAILED,
            None if valid else 1,
            None if valid else 8,
        )

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    await app.start()

    try:
        result = await run(tools, source="value = 42")

        assert result.success == valid
        assert result.output["valid"] == valid
        assert store.summary().finished == 1

    finally:
        await app.stop()


@pytest.mark.parametrize("args", [
    {},
    {"source": b"value = 42"},
    {"path": "example.py"},
    {"source": "value = 42", "command": "ls"},
    {"source": "value = 42", "timeout_seconds": True},
    {"source": "value = 42", "job_id": "invalid"},
    {"source": "x" * (MAX_PAYLOAD + 1)},
])
async def test_invalid_arguments(env, args):
    app, tools, store = env

    result = await run(tools, **args)

    assert not result.success
    assert store.summary().total == 0


async def test_inactive_component(env):
    app, tools, store = env

    result = await run(tools, source="value = 42")

    assert not result.success
    assert store.summary().total == 0


async def test_duplicate_and_conflict(env, monkeypatch):
    app, tools, store = env

    calls = []

    async def execute(self, job):
        calls.append(job.job_id)

        return LinuxWorkerResult(
            job.job_id, job.digest, LinuxWorkerJobState.PASSED
        )

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    await app.start()

    try:
        args = {
            "source": "value = 42",
            "job_id": "a" * 32,
        }

        first, second = await asyncio.gather(
            run(tools, **args),
            run(tools, **args),
        )

        assert first.success and second.success
        assert len(calls) == 1
        assert store.summary().total == 1

        conflict = await run(
            tools,
            source="value = 99",
            job_id=args["job_id"],
        )

        assert not conflict.success
        assert store.summary().total == 1

    finally:
        await app.stop()


async def test_timeout_preserves_job(env, monkeypatch):
    app, tools, store = env

    entered = asyncio.Event()
    release = asyncio.Event()
    calls = []

    async def execute(self, job):
        calls.append(job.job_id)
        entered.set()

        await release.wait()

        return LinuxWorkerResult(
            job.job_id,
            job.digest,
            LinuxWorkerJobState.PASSED,
        )

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    await app.start()

    try:
        args = {
            "source": "value = 42",
            "job_id": "b" * 32,
        }

        task = asyncio.create_task(run(tools, **args))

        await asyncio.wait_for(entered.wait(), 5)

        first = await asyncio.wait_for(task, 5)

        assert not first.success
        assert first.output["state"] == "pending"
        assert store.summary().running == 1

        release.set()

        second = await run(tools, **args)

        assert second.success
        assert len(calls) == 1
        assert store.summary().finished == 1

    finally:
        release.set()
        await app.stop()
