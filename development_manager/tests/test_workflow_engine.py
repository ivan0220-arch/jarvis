from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)


async def test_workflow_success(orchestrator_component, kb):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=60.0,
            knowledge_base=kb,
        )

        workflow = Workflow(
            workflow_id="WF-001",
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="ARCH-001",
                        description="Scan project",
                        context={"arguments": {"root": "."}},
                    ),
                ),
                WorkflowStep(
                    agent_name="Developer Agent",
                    task=AgentTask(
                        task_id="DEV-001",
                        description="Check syntax",
                        context={
                            "arguments": {
                                "path": "development_manager/core/tool.py",
                            }
                        },
                    ),
                    depends_on=("ARCH-001",),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is True
        assert len(result.results) == 2
        assert result.results["ARCH-001"].output["tool"] == "project_scan"
        assert (
            result.results["DEV-001"].output["tool"]
            == "python_syntax_check"
        )
        assert kb.count_tasks() == 2

    finally:
        await app.stop()


async def test_workflow_tool_failure_stops_workflow(
    orchestrator_component,
):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
        )

        workflow = Workflow(
            workflow_id="WF-FAIL",
            steps=[
                WorkflowStep(
                    agent_name="Developer Agent",
                    task=AgentTask(
                        task_id="DEV-BAD",
                        description="Bad path",
                        context={
                            "arguments": {
                                "path": "nonexistent/file.py",
                            }
                        },
                    ),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is False
        assert result.error is not None
        assert "tool failed" in result.error.lower()
        assert len(result.results) == 0

    finally:
        await app.stop()


async def test_workflow_dependency_not_met(orchestrator_component):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
        )

        workflow = Workflow(
            workflow_id="WF-DEP",
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="ARCH-002",
                        description="Scan",
                        context={"arguments": {"root": "."}},
                    ),
                    depends_on=("UNKNOWN-001",),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is False
        assert "depends on unfinished" in result.error

    finally:
        await app.stop()


async def test_failed_tool_prevents_dependent_step(
    orchestrator_component, monkeypatch,
):
    from unittest.mock import AsyncMock

    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    orchestrator = orchestrator_component.orchestrator

    execute = AsyncMock(wraps=orchestrator.execute_task)
    monkeypatch.setattr(orchestrator, "execute_task", execute)

    try:
        engine = WorkflowEngine(
            orchestrator,
            timeout_seconds=30.0,
        )

        workflow = Workflow(
            workflow_id="WF-TOOL-FAILURE",
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="BAD-001",
                        description="Run unknown tool",
                        context={"tool": "nonexistent_test_tool"},
                    ),
                ),
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="NEXT-001",
                        description="Dependent task",
                        context={
                            "tool": "echo",
                            "arguments": {"value": "must not run"},
                        },
                    ),
                    depends_on=("BAD-001",),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is False
        assert result.error is not None
        assert "nonexistent_test_tool" in result.error
        assert "NEXT-001" not in result.results

        execute.assert_awaited_once()
        assert execute.await_args.args[1].task_id == "BAD-001"

    finally:
        await app.stop()
