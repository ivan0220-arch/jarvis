import tempfile
from pathlib import Path

import pytest

from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.core.event_types import EventType
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)


@pytest.fixture
def multi_agent_project():
    with tempfile.TemporaryDirectory(
        prefix="multi-agent-integration-",
        dir=Path.cwd(),
    ) as directory:
        root = Path(directory)

        files = {
            "core_lib.py": "VALUE = 42\n",
            "consumer.py": "from core_lib import VALUE\nresult = VALUE\n",
            "unrelated.py": "number = 123\n",
        }

        for name, content in files.items():
            (root / name).write_text(content, encoding="utf-8")

        yield root


async def test_four_agents_work_together(
    orchestrator_component,
    multi_agent_project,
    kb,
):
    root = multi_agent_project

    original_files = {
        file.name: file.read_bytes()
        for file in root.glob("*.py")
    }

    app = Application()
    app.registry.register(orchestrator_component)

    completed = []

    async def collect_event(event):
        completed.append((
            event.payload["task_id"],
            event.payload["agent"],
        ))

    await app.event_bus.subscribe(
        EventType.TASK_COMPLETED.value,
        collect_event,
    )

    workflow = Workflow(
        workflow_id="MULTI-AGENT-001",
        steps=[
            WorkflowStep(
                agent_name="Architect Agent",
                task=AgentTask(
                    task_id="MA-ARCH",
                    description="Analyze project structure",
                    context={
                        "arguments": {
                            "root": str(root),
                        },
                    },
                ),
            ),
            WorkflowStep(
                agent_name="Developer Agent",
                task=AgentTask(
                    task_id="MA-DEV",
                    description="Validate core module",
                    context={
                        "arguments": {
                            "path": str(root / "core_lib.py"),
                        },
                    },
                ),
                depends_on=("MA-ARCH",),
            ),
            WorkflowStep(
                agent_name="Testing Agent",
                task=AgentTask(
                    task_id="MA-TEST",
                    description="Validate dependent module",
                    context={
                        "arguments": {
                            "path": str(root / "consumer.py"),
                        },
                    },
                ),
                depends_on=("MA-DEV",),
            ),
            WorkflowStep(
                agent_name="Security Agent",
                task=AgentTask(
                    task_id="MA-SEC",
                    description="Analyze module dependencies",
                    context={
                        "arguments": {
                            "root": str(root),
                            "changed": "core_lib.py",
                        },
                    },
                ),
                depends_on=("MA-TEST",),
            ),
        ],
    )

    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
            knowledge_base=kb,
            event_bus=app.event_bus,
        )

        result = await engine.run(workflow)

        assert result.success is True, result.error

        expected = [
            ("MA-ARCH", "Architect Agent", "project_scan"),
            ("MA-DEV", "Developer Agent", "python_syntax_check"),
            ("MA-TEST", "Testing Agent", "python_syntax_check"),
            ("MA-SEC", "Security Agent", "dependency_graph"),
        ]

        assert list(result.results) == [
            task_id for task_id, _, _ in expected
        ]

        assert completed == [
            (task_id, agent)
            for task_id, agent, _ in expected
        ]

        # Verify each agent's identity and tool
        for task_id, agent, tool in expected:
            item = result.results[task_id]

            assert item.success is True
            assert item.agent_name == agent
            assert item.output["agent"] == agent
            assert item.output["task_id"] == task_id
            assert item.output["tool"] == tool
            assert item.output["success"] is True

            stored = kb.get_task(task_id)

            assert stored is not None
            assert stored.success is True
            assert stored.agent == agent
            assert stored.output["tool"] == tool

        # Validate actual dependency graph
        graph = result.results["MA-SEC"].output["output"]

        assert graph["changed"] == "core_lib.py"
        assert graph["affected_count"] == 1

        affected = {
            str(module)
            .replace("\\", "/")
            .removesuffix(".py")
            .replace("/", ".")
            .split(".")[-1]
            for module in graph["affected"]
        }

        assert affected == {"consumer"}

        # Verify all results were persisted
        assert kb.count_tasks() == 4

        # Verify agents did not modify source files
        current_files = {
            file.name: file.read_bytes()
            for file in root.glob("*.py")
        }

        assert current_files == original_files

    finally:
        await app.stop()

    assert app.running is False
