import asyncio

from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)


def _ensure_re_tools(tools):
    """Ensure RE tools are registered in the shared tool registry."""
    from development_manager.tools.reverse_engineering import (
        BinaryInfoTool,
        DisassembleTool,
        HashFileTool,
        StringsExtractTool,
    )
    for cls in (BinaryInfoTool, StringsExtractTool, HashFileTool, DisassembleTool):
        try:
            tools.get(cls.name)
        except KeyError:
            tools.register(cls())


async def test_re_agent_requires_approval_by_agent_flag(
    orchestrator_component, approval_manual
):
    """#197: RE agent requires approval even if step.requires_approval=False."""
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        async def reject_later():
            await asyncio.sleep(0.1)
            pending = approval_manual.list_pending()
            assert len(pending) == 1
            approval_manual.reject(pending[0].request_id)

        task = asyncio.create_task(reject_later())

        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
            approval_system=approval_manual,
        )

        workflow = Workflow(
            workflow_id="WF-RE-REJECT",
            steps=[
                WorkflowStep(
                    agent_name="Reverse Engineering Agent",
                    task=AgentTask(
                        task_id="RE-REJECT-001",
                        description="Hash sample binary",
                        context={
                            "tool": "hash_file",
                            "arguments": {"path": "sample.bin"},
                        },
                    ),
                    # requires_approval intentionally False
                ),
            ],
        )

        result = await engine.run(workflow)
        await task

        assert result.success is False
        assert "rejected by approval" in (result.error or "").lower()
    finally:
        await app.stop()


async def test_re_agent_auto_approved_and_runs(
    orchestrator_component, approval_auto, tools, tmp_path, monkeypatch
):
    """#197: with auto-approve, RE agent runs normally."""
    from development_manager.tools import reverse_engineering as re_mod

    monkeypatch.setattr(re_mod, "SANDBOX_DIR", tmp_path)
    (tmp_path / "sample.bin").write_bytes(b"MZ" + b"\x00" * 10)

    _ensure_re_tools(tools)

    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
            approval_system=approval_auto,
        )

        workflow = Workflow(
            workflow_id="WF-RE-OK",
            steps=[
                WorkflowStep(
                    agent_name="Reverse Engineering Agent",
                    task=AgentTask(
                        task_id="RE-OK-001",
                        description="Hash sample binary",
                        context={
                            "tool": "hash_file",
                            "arguments": {"path": "sample.bin"},
                        },
                    ),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is True
        assert result.results["RE-OK-001"].output.get("tool") == "hash_file"
        assert "sha256" in result.results["RE-OK-001"].output["output"]
    finally:
        await app.stop()


async def test_non_re_agent_unaffected(
    orchestrator_component, approval_auto
):
    """Other agents (e.g., Architect) still don't require approval."""
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
            approval_system=approval_auto,
        )

        workflow = Workflow(
            workflow_id="WF-NO-APPROVAL",
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="ARCH-NO-APPROVAL",
                        description="Scan project",
                        context={"arguments": {"root": "."}},
                    ),
                ),
            ],
        )

        result = await engine.run(workflow)
        assert result.success is True
    finally:
        await app.stop()