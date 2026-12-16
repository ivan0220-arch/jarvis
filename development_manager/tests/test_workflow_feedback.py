from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)
from development_manager.knowledge.feedback_store import FeedbackStore


async def test_workflow_failure_records_auto_feedback(
    orchestrator_component, tmp_path
):
    """#99: workflow failure writes auto-feedback."""
    fb = FeedbackStore(tmp_path / "feedback.sqlite3")

    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
            feedback_store=fb,
        )

        workflow = Workflow(
            workflow_id="WF-FB-FAIL",
            steps=[
                WorkflowStep(
                    agent_name="Developer Agent",
                    task=AgentTask(
                        task_id="FB-BAD-001",
                        description="Bad path",
                        context={"arguments": {"path": "nonexistent/file.py"}},
                    ),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is False
        records = fb.get_for_task("FB-BAD-001")
        assert len(records) == 1
        assert records[0].is_correct is False
        assert records[0].source == "auto"
        assert "auto:" in records[0].comment
    finally:
        await app.stop()


async def test_workflow_success_does_not_record_failure_feedback(
    orchestrator_component, tmp_path
):
    """Successful workflow does NOT write failure feedback."""
    fb = FeedbackStore(tmp_path / "feedback.sqlite3")

    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=60.0,
            feedback_store=fb,
        )

        workflow = Workflow(
            workflow_id="WF-FB-OK",
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="FB-OK-001",
                        description="Scan project",
                        context={"arguments": {"root": "."}},
                    ),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is True
        assert len(fb.get_for_task("FB-OK-001")) == 0
    finally:
        await app.stop()