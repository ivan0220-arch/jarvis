import asyncio

import pytest

from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.core.tool import Tool, ToolResult
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)
from development_manager.knowledge.feedback_store import FeedbackStore
from development_manager.knowledge.knowledge_base import KnowledgeBase


class PersistenceProbeTool(Tool):
    name = "persistence_probe"

    async def run(self, request):
        mode = request.arguments["mode"]

        if mode == "timeout":
            await asyncio.Event().wait()

        if mode == "exception":
            raise RuntimeError("Simulated execution exception")

        return ToolResult(
            tool=self.name,
            success=False,
            error="Simulated execution failure",
        )


@pytest.mark.parametrize(
    "mode,expected_error",
    [
        ("failure", "Simulated execution failure"),
        ("exception", "Simulated execution exception"),
        ("timeout", "timed out"),
    ],
)
async def test_failed_execution_is_persisted(
    mode,
    expected_error,
    tools,
    orchestrator_component,
    kb,
    tmp_path,
):
    tools.register(PersistenceProbeTool())

    feedback = FeedbackStore(
        tmp_path / "feedback.sqlite3"
    )

    app = Application()
    app.registry.register(orchestrator_component)

    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=0.1 if mode == "timeout" else 10.0,
            knowledge_base=kb,
            feedback_store=feedback,
        )

        workflow = Workflow(
            workflow_id="PERSISTENCE-CHECK",
            steps=[
                WorkflowStep(
                    agent_name="Developer Agent",
                    task=AgentTask(
                        task_id="PERSIST-FAILED",
                        description="Simulated failed execution",
                        context={
                            "tool": "persistence_probe",
                            "arguments": {"mode": mode},
                        },
                    ),
                ),
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="PERSIST-BLOCKED",
                        description="Must not execute",
                        context={"tool": "echo"},
                    ),
                    depends_on=("PERSIST-FAILED",),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is False
        assert expected_error.lower() in result.error.lower()

        reopened = KnowledgeBase(kb.db_path)

        record = reopened.get_task("PERSIST-FAILED")

        assert record is not None, "Failed execution was not persisted"
        assert record.success is False
        assert record.agent == "Developer Agent"
        assert record.error is not None
        assert expected_error.lower() in record.error.lower()

        assert reopened.get_task("PERSIST-BLOCKED") is None
        assert reopened.count_tasks() == 1

        failures = reopened.find_failures(
            agent="Developer Agent"
        )

        assert len(failures) == 1
        assert failures[0].task_id == "PERSIST-FAILED"

        records = feedback.get_for_task("PERSIST-FAILED")

        assert len(records) == 1
        assert records[0].is_correct is False
        assert records[0].source == "auto"

    finally:
        await app.stop()
