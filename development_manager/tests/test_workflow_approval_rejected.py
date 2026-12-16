import asyncio

from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)


async def test_approval_rejection_blocks_workflow(
    orchestrator_component, approval_manual
):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        async def reject_later() -> None:
            await asyncio.sleep(0.1)
            pending = approval_manual.list_pending()
            assert len(pending) == 1
            approval_manual.reject(pending[0].request_id)

        task = asyncio.create_task(reject_later())

        workflow = Workflow(
            workflow_id="WF-REJECT",
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="ARCH-R-001",
                        description="Scan (requires approval)",
                        context={"arguments": {"root": "."}},
                    ),
                    requires_approval=True,
                ),
            ],
        )

        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
            approval_system=approval_manual,
        )

        result = await engine.run(workflow)

        await task

        assert result.success is False
        assert result.error is not None
        assert "rejected" in result.error.lower()
        assert len(result.results) == 0
    finally:
        await app.stop()