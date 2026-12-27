import asyncio

import pytest

from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.core.event_types import EventType
from development_manager.core.tool import Tool, ToolResult
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)
from development_manager.knowledge.knowledge_base import KnowledgeBase


@pytest.mark.parametrize("failure_mode", ["cancel", "timeout"])
async def test_system_recovers_from_interrupted_workflow(
    failure_mode,
    tools,
    agent_registry,
    orchestrator_component,
    kb,
):
    entered = asyncio.Event()
    released = asyncio.Event()
    calls = []

    class RecoveryProbe(Tool):
        name = "recovery_probe"

        async def run(self, request):
            mode = request.arguments["mode"]
            calls.append(mode)

            if mode == "block":
                entered.set()

                try:
                    await asyncio.Event().wait()
                finally:
                    released.set()

            return ToolResult(
                tool=self.name,
                success=True,
                output={"mode": mode},
            )

    tools.register(RecoveryProbe())

    app = Application()
    app.registry.register(orchestrator_component)

    developer = agent_registry.get("Developer Agent")
    orchestrator = orchestrator_component.orchestrator

    def make_workflow(prefix, mode):
        return Workflow(
            workflow_id=prefix,
            steps=[
                WorkflowStep(
                    agent_name="Developer Agent",
                    task=AgentTask(
                        task_id=f"{prefix}-FIRST",
                        description="Recovery probe",
                        context={
                            "tool": "recovery_probe",
                            "arguments": {"mode": mode},
                        },
                    ),
                ),
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id=f"{prefix}-NEXT",
                        description="Dependent recovery step",
                        context={
                            "tool": "recovery_probe",
                            "arguments": {"mode": "dependent"},
                        },
                    ),
                    depends_on=(f"{prefix}-FIRST",),
                ),
            ],
        )

    await app.start()

    running = None

    try:
        engine = WorkflowEngine(
            orchestrator,
            timeout_seconds=1.0 if failure_mode == "timeout" else 30.0,
            knowledge_base=kb,
            event_bus=app.event_bus,
        )

        running = asyncio.create_task(
            engine.run(make_workflow("INTERRUPTED", "block"))
        )

        await asyncio.wait_for(entered.wait(), timeout=3)

        assert developer.active_task_count == 1

        # Another agent remains operational
        independent = await orchestrator.execute_task(
            "Architect Agent",
            AgentTask(
                task_id="INDEPENDENT",
                description="Independent health check",
                context={
                    "tool": "echo",
                    "arguments": {"healthy": True},
                },
            ),
        )

        assert independent.success is True

        # Cancel or time out the blocked workflow
        if failure_mode == "cancel":
            running.cancel()

            with pytest.raises(asyncio.CancelledError):
                await running

            task_cancelled = app.event_history.get_by_type(
                EventType.TASK_CANCELLED.value
            )

            workflow_cancelled = app.event_history.get_by_type(
                EventType.WORKFLOW_CANCELLED.value
            )

            assert len(task_cancelled) == 1
            assert len(workflow_cancelled) == 1

            assert task_cancelled[0].payload["task_id"] == "INTERRUPTED-FIRST"

            assert (
                workflow_cancelled[0].payload["workflow_id"]
                == "INTERRUPTED"
            )

            assert not app.event_history.get_by_type(
                EventType.WORKFLOW_FAILED.value
            )

        else:
            result = await asyncio.wait_for(
                running,
                timeout=5,
            )

            assert result.success is False
            assert "timed out" in result.error

            failed = kb.get_task("INTERRUPTED-FIRST")

            assert failed is not None
            assert failed.success is False

        await asyncio.wait_for(released.wait(), timeout=3)

        assert developer.active_task_count == 0
        assert developer.state.value == "running"
        assert calls == ["block"]

        assert kb.get_task("INTERRUPTED-NEXT") is None
        assert app.running is True

        # Recover without application restart
        recovered = await engine.run(
            make_workflow("RECOVERED", "success")
        )

        assert recovered.success is True
        assert calls == ["block", "success", "dependent"]

        assert kb.get_task("RECOVERED-FIRST").success is True
        assert kb.get_task("RECOVERED-NEXT").success is True

        # Stop and restart the entire application
        await asyncio.wait_for(app.stop(), timeout=5)

        assert app.running is False

        for agent in agent_registry:
            assert agent.state.value == "stopped"
            assert agent.active_task_count == 0

        await app.start()

        assert app.running is True

        after_restart = await engine.run(
            make_workflow("RESTARTED", "success")
        )

        assert after_restart.success is True

        # Persistent records remain available
        reopened = KnowledgeBase(kb.db_path)

        for prefix in ("RECOVERED", "RESTARTED"):
            for suffix in ("FIRST", "NEXT"):
                record = reopened.get_task(
                    f"{prefix}-{suffix}"
                )

                assert record is not None
                assert record.success is True

        assert len(
            app.event_history.get_by_type(
                EventType.APPLICATION_STARTED.value
            )
        ) == 2

        assert len(
            app.event_history.get_by_type(
                EventType.WORKFLOW_COMPLETED.value
            )
        ) == 2

        assert app.event_bus.stats["active_handlers"] == 0

    finally:
        if running is not None and not running.done():
            running.cancel()
            await asyncio.gather(
                running,
                return_exceptions=True,
            )

        await app.stop()

    assert app.running is False
