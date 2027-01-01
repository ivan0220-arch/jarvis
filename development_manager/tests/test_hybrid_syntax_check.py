import pytest

from development_manager.core.application import Application
from development_manager.core.tool import ToolRegistry, ToolRequest

from development_manager.security.path_policy import FileAccessPolicy
from development_manager.tools.deterministic import PythonSyntaxCheckTool
from development_manager.tools.linux_syntax_check import LinuxSyntaxCheckTool
from development_manager.tools.hybrid_syntax_check import HybridSyntaxCheckTool

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerResult,
    LinuxWorkerJobState,
)
from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.linux_worker_component import LinuxWorkerComponent
from development_manager.execution.linux_worker_service import LinuxWorkerService
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock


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

    worker = LinuxWorkerComponent(runtime)

    app = Application()
    app.registry.register(worker)

    tools = ToolRegistry()

    tools.register(
        PythonSyntaxCheckTool(FileAccessPolicy(tmp_path))
    )

    tools.register(
        LinuxSyntaxCheckTool(worker, wait_seconds=0.3)
    )

    tools.register(HybridSyntaxCheckTool(tools))

    (tmp_path / "sample.py").write_text(
        "value = 42\n", encoding="utf-8"
    )

    return app, tools, store


async def run(tools, **args):
    return await tools.execute(
        ToolRequest("hybrid_syntax_check", args)
    )


async def test_windows_route(env):
    app, tools, store = env

    result = await run(tools, path="sample.py")

    assert result.success
    assert result.output["environment"] == "windows"
    assert result.output["result"]["valid"]
    assert store.summary().total == 0


async def test_windows_path_policy(env):
    app, tools, store = env

    result = await run(tools, path="../outside.py")

    assert not result.success
    assert store.summary().total == 0


@pytest.mark.parametrize("valid", [True, False])
async def test_linux_route(env, monkeypatch, valid):
    app, tools, store = env

    async def execute(self, job):
        return LinuxWorkerResult(
            job.job_id,
            job.digest,
            LinuxWorkerJobState.PASSED if valid
            else LinuxWorkerJobState.FAILED,
        )

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    await app.start()

    try:
        result = await run(tools, source="value = 42")

        assert result.success == valid
        assert result.output["environment"] == "linux"
        assert store.summary().finished == 1

    finally:
        await app.stop()


async def test_linux_failure_no_windows_fallback(env, monkeypatch):
    app, tools, store = env
    calls = []

    async def windows(self, request):
        calls.append(request)
        raise AssertionError("Windows fallback forbidden")

    monkeypatch.setattr(PythonSyntaxCheckTool, "run", windows)

    result = await run(tools, source="value = 42")

    assert not result.success
    assert result.output["environment"] == "linux"
    assert calls == []
    assert store.summary().total == 0


@pytest.mark.parametrize("args", [
    {},
    {"source": "value = 42", "path": "sample.py"},
    {"source": "value = 42", "command": "ls"},
    {"path": "sample.py", "timeout_seconds": 30},
    {"path": ""},
    {"path": 123},
    {"source": "value = 42", "environment": "windows"},
])
async def test_invalid_routing(env, args):
    app, tools, store = env

    result = await run(tools, **args)

    assert not result.success
    assert store.summary().total == 0
