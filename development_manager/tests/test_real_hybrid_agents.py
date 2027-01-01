from development_manager.tools.hybrid_syntax_check import HybridSyntaxCheckTool

import sys

import pytest

from development_manager.core.application import Application
from development_manager.core.tool import ToolRegistry
from development_manager.core.contracts import ComponentState
from development_manager.core.orchestrator_component import (
    OrchestratorComponent,
)

from development_manager.agents.base_agent import AgentTask
from development_manager.agents.agent_registry import AgentRegistry
from development_manager.agents.developer_agent import DeveloperAgent
from development_manager.agents.testing_agent import TestingAgent

from development_manager.security.path_policy import FileAccessPolicy
from development_manager.tools.deterministic import PythonSyntaxCheckTool
from development_manager.tools.linux_syntax_check import LinuxSyntaxCheckTool

from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.linux_worker_component import LinuxWorkerComponent
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows and WSL required",
)
@pytest.mark.parametrize("hybrid", [False, True])
async def test_real_hybrid_agents(tmp_path, hybrid):
    store = LinuxWorkerQueueStore(
        tmp_path / "queue.sqlite3", create=True
    )

    runtime = LinuxWorkerRuntime(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
        poll_interval=0.1,
    )

    worker = LinuxWorkerComponent(runtime)

    tools = ToolRegistry()

    tools.register(
        PythonSyntaxCheckTool(FileAccessPolicy(tmp_path))
    )

    tools.register(LinuxSyntaxCheckTool(worker))
    tools.register(HybridSyntaxCheckTool(tools))


    developer = DeveloperAgent(tools=tools, hybrid_syntax=hybrid)
    tester = TestingAgent(tools=tools, hybrid_syntax=hybrid)

    agents = AgentRegistry()
    agents.register(developer)
    agents.register(tester)

    app = Application()
    app.registry.register(worker)
    app.registry.register(OrchestratorComponent(agents))

    (tmp_path / "sample.py").write_text(
        "value = 42\n", encoding="utf-8"
    )

    await app.start()

    try:
        windows = await developer.execute(
            AgentTask(
                task_id="WINDOWS-001",
                description="Check Windows Python source",
                context={
                    "arguments": {"path": "sample.py"},
                },
            )
        )

        assert windows.success
        assert windows.output["tool"] == (
            "hybrid_syntax_check" if hybrid else "python_syntax_check"
        )

        if hybrid:
            assert windows.output["output"]["environment"] == "windows"


        print("DEVELOPER WINDOWS TOOL OK")

        linux = await developer.execute(
            AgentTask(
                task_id="LINUX-001",
                description="Check source inside Ubuntu sandbox",
                context={
                    **({} if hybrid else {"tool": "linux_syntax_check"}),
                    "arguments": {
                        "source": "raise RuntimeError('MUST NEVER EXECUTE')",
                    },
                },
            )
        )

        assert linux.success
        if hybrid:
            assert linux.output["tool"] == "hybrid_syntax_check"
            assert linux.output["output"]["environment"] == "linux"
            assert linux.output["output"]["result"]["state"] == "passed"
        else:
            assert linux.output["output"]["state"] == "passed"

        print("DEVELOPER UBUNTU TOOL OK")

        test = await tester.execute(
            AgentTask(
                task_id="LINUX-002",
                description="Detect invalid Python syntax",
                context={
                    **({} if hybrid else {"tool": "linux_syntax_check"}),
                    "arguments": {
                        "source": "def broken(:\n    pass\n",
                    },
                },
            )
        )

        assert not test.success
        if hybrid:
            assert test.output["output"]["environment"] == "linux"
            assert test.output["output"]["result"]["state"] == "failed"
        else:
            assert test.output["output"]["state"] == "failed"

        print("TESTING AGENT UBUNTU DIAGNOSTICS OK")

        assert (await worker.health_check()).healthy

        summary = store.summary()

        assert summary.finished == 2
        assert summary.passed == 1
        assert summary.failed == 1

    finally:
        await app.stop()

    assert worker.state == ComponentState.STOPPED
    assert developer.state == ComponentState.STOPPED
    assert tester.state == ComponentState.STOPPED

    print("HYBRID AGENTS CLEAN SHUTDOWN OK")
    print("REAL HYBRID AGENTS OK")
