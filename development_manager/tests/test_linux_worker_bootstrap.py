import sys

import pytest

from development_manager.core.application import Application
from development_manager.core.contracts import ComponentState
from development_manager.core.tool import ToolRegistry, ToolRequest
from development_manager.security.path_policy import FileAccessPolicy
from development_manager.tools.deterministic import PythonSyntaxCheckTool
from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.linux_worker_bootstrap import (
    configure_linux_worker,
    read_linux_worker_enabled,
)


@pytest.mark.parametrize("value, expected", [
    ("0", False),
    ("1", True),
])
def test_flag(monkeypatch, value, expected):
    monkeypatch.setenv("JARVIS_LINUX_WORKER_ENABLED", value)
    assert read_linux_worker_enabled() is expected


def test_default_flag(monkeypatch):
    monkeypatch.delenv("JARVIS_LINUX_WORKER_ENABLED", raising=False)
    assert not read_linux_worker_enabled()


def test_invalid_flag(monkeypatch):
    monkeypatch.setenv("JARVIS_LINUX_WORKER_ENABLED", "invalid")
    with pytest.raises(ValueError):
        read_linux_worker_enabled()


def test_disabled(tmp_path):
    app = Application()
    tools = ToolRegistry()
    root = tmp_path / "worker"

    assert configure_linux_worker(app, tools, root) is None
    assert not root.exists()
    assert not tools.names()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows WSL required")
async def test_real_bootstrap(tmp_path):
    app = Application()
    tools = ToolRegistry()

    tools.register(
        PythonSyntaxCheckTool(FileAccessPolicy(tmp_path))
    )

    root = tmp_path / "worker"

    worker = configure_linux_worker(
        app, tools, root, enabled=True
    )

    await app.start()

    try:
        result = await tools.execute(
            ToolRequest(
                name="hybrid_syntax_check",
                arguments={
                    "source": "raise RuntimeError('MUST NEVER EXECUTE')",
                },
            )
        )

        assert result.success
        assert result.output["environment"] == "linux"
        assert result.output["result"]["state"] == "passed"

        print("LINUX WORKER BOOTSTRAP OK")
        print("HYBRID ROUTING OK")

    finally:
        await app.stop()

    assert worker.state == ComponentState.STOPPED

    restored = LinuxWorkerQueueStore(root / "queue.sqlite3")
    assert restored.summary().passed == 1

    print("CLEAN SHUTDOWN OK")
    print("PERSISTENT QUEUE OK")
