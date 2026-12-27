from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.core.event_types import EventType
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)
from development_manager.knowledge.feedback_store import FeedbackStore
from development_manager.knowledge.knowledge_base import KnowledgeBase


import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def workspace_project():
    with tempfile.TemporaryDirectory(
        prefix="workflow-integration-",
        dir=Path.cwd(),
    ) as directory:
        yield Path(directory)


async def test_workflow_full_cycle(
    orchestrator_component,
    agent_registry,
    kb,
    tmp_path,
    workspace_project,
):
    project = workspace_project

    source = project / "sample.py"
    source.write_text("answer = 42\n", encoding="utf-8")

    (project / "README.md").write_text(
        "Integration test project",
        encoding="utf-8",
    )

    feedback_path = tmp_path / "feedback.sqlite3"
    feedback = FeedbackStore(feedback_path)

    app = Application()
    app.registry.register(orchestrator_component)

    events = []

    async def collect_event(event):
        events.append(event)

    event_types = (
        EventType.WORKFLOW_STARTED,
        EventType.WORKFLOW_COMPLETED,
        EventType.WORKFLOW_FAILED,
        EventType.TASK_STARTED,
        EventType.TASK_COMPLETED,
        EventType.TASK_FAILED,
    )

    for event_type in event_types:
        await app.event_bus.subscribe(
            event_type.value,
            collect_event,
        )

    def make_workflow(prefix):
        return Workflow(
            workflow_id=prefix,
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id=f"{prefix}-SCAN",
                        description="Scan temporary project",
                        context={
                            "arguments": {
                                "root": str(project),
                            },
                        },
                    ),
                ),
                WorkflowStep(
                    agent_name="Developer Agent",
                    task=AgentTask(
                        task_id=f"{prefix}-CHECK",
                        description="Check Python source",
                        context={
                            "arguments": {
                                "path": str(source),
                            },
                        },
                    ),
                    depends_on=(f"{prefix}-SCAN",),
                ),
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id=f"{prefix}-FINAL",
                        description="Complete project inspection",
                        context={
                            "tool": "echo",
                            "arguments": {
                                "status": "verified",
                            },
                        },
                    ),
                    depends_on=(f"{prefix}-CHECK",),
                ),
            ],
        )

    def workflow_events(prefix):
        return [
            event.name
            for event in events
            if event.payload.get("workflow_id") == prefix
        ]

    success_events = [
        EventType.WORKFLOW_STARTED.value,
        EventType.TASK_STARTED.value,
        EventType.TASK_COMPLETED.value,
        EventType.TASK_STARTED.value,
        EventType.TASK_COMPLETED.value,
        EventType.TASK_STARTED.value,
        EventType.TASK_COMPLETED.value,
        EventType.WORKFLOW_COMPLETED.value,
    ]

    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
            knowledge_base=kb,
            feedback_store=feedback,
            event_bus=app.event_bus,
        )

        # 1. Successful workflow
        first = await engine.run(make_workflow("FIRST"))

        assert first.success is True, first.error
        assert list(first.results) == [
            "FIRST-SCAN",
            "FIRST-CHECK",
            "FIRST-FINAL",
        ]

        assert first.results["FIRST-SCAN"].output["tool"] == "project_scan"
        assert first.results["FIRST-CHECK"].output["tool"] == "python_syntax_check"
        assert first.results["FIRST-FINAL"].output["tool"] == "echo"

        assert kb.count_tasks() == 3
        assert workflow_events("FIRST") == success_events

        # 2. Simulate a missing source file
        source.unlink()

        broken = await engine.run(make_workflow("BROKEN"))

        assert broken.success is False
        assert broken.error is not None
        assert "BROKEN-CHECK" in broken.error

        assert "BROKEN-SCAN" in broken.results
        assert "BROKEN-FINAL" not in broken.results
        assert kb.get_task("BROKEN-FINAL") is None

        assert workflow_events("BROKEN") == [
            EventType.WORKFLOW_STARTED.value,
            EventType.TASK_STARTED.value,
            EventType.TASK_COMPLETED.value,
            EventType.TASK_STARTED.value,
            EventType.TASK_FAILED.value,
            EventType.WORKFLOW_FAILED.value,
        ]

        records = feedback.get_for_task("BROKEN-CHECK")

        assert len(records) == 1
        assert records[0].is_correct is False
        assert records[0].source == "auto"

        # 3. Restore source and repeat without restarting
        source.write_text("answer = 42\n", encoding="utf-8")

        recovered = await engine.run(make_workflow("RECOVERED"))

        assert recovered.success is True, recovered.error
        assert list(recovered.results) == [
            "RECOVERED-SCAN",
            "RECOVERED-CHECK",
            "RECOVERED-FINAL",
        ]

        assert workflow_events("RECOVERED") == success_events

        # 4. Verify persistent storage
        reopened = KnowledgeBase(kb.db_path)

        for prefix in ("FIRST", "RECOVERED"):
            for suffix in ("SCAN", "CHECK", "FINAL"):
                task_id = f"{prefix}-{suffix}"
                record = reopened.get_task(task_id)

                assert record is not None
                assert record.success is True

                assert feedback.get_for_task(task_id) == []

        assert reopened.get_task("BROKEN-FINAL") is None

        reopened_feedback = FeedbackStore(feedback_path)
        assert len(
            reopened_feedback.get_for_task("BROKEN-CHECK")
        ) == 1

        # 5. Agents remain operational
        assert app.running is True

        for agent in agent_registry:
            assert agent.state.value == "running"

    finally:
        await app.stop()

    assert app.running is False

    for agent in agent_registry:
        assert agent.state.value == "stopped"
