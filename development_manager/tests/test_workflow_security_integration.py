import asyncio

import httpx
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
from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)
from jarvis.gateway.api import auth, server
from jarvis.gateway.api.api_keys import ApiKeyStore


@pytest.mark.parametrize("decision", ["grant", "reject", "timeout"])
async def test_workflow_approval_full_cycle(
    decision,
    tools,
    orchestrator_component,
    kb,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")
    monkeypatch.setenv("JARVIS_PASSWORD", "test-owner-password")

    feedback = FeedbackStore(tmp_path / "feedback.sqlite3")

    approval = ApprovalSystem(
        default_timeout=1.0 if decision == "timeout" else 10.0,
        auto_approve=False,
        feedback_store=feedback,
    )

    calls = []

    class ApprovalIntegrationProbe(Tool):
        name = "approval_integration_probe"

        async def run(self, request):
            calls.append(request.arguments["step"])

            return ToolResult(
                tool=self.name,
                success=True,
                output={"executed": True},
            )

    tools.register(ApprovalIntegrationProbe())

    application = Application()
    application.registry.register(orchestrator_component)

    monkeypatch.setattr(server, "approval_system", approval)
    monkeypatch.setattr(server, "wf_app", application)

    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    key = store.create("integration-automation")

    monkeypatch.setattr(
        auth,
        "get_api_key_store",
        lambda: store,
    )

    workflow = Workflow(
        workflow_id="SECURITY-INTEGRATION",
        steps=[
            WorkflowStep(
                agent_name="Developer Agent",
                task=AgentTask(
                    task_id="SEC-PROTECTED",
                    description="Simulated protected operation",
                    context={
                        "tool": "approval_integration_probe",
                        "arguments": {"step": "protected"},
                    },
                ),
                requires_approval=True,
            ),
            WorkflowStep(
                agent_name="Architect Agent",
                task=AgentTask(
                    task_id="SEC-DEPENDENT",
                    description="Dependent operation",
                    context={
                        "tool": "approval_integration_probe",
                        "arguments": {"step": "dependent"},
                    },
                ),
                depends_on=("SEC-PROTECTED",),
            ),
        ],
    )

    await application.start()

    running = None

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=30.0,
            approval_system=approval,
            knowledge_base=kb,
            feedback_store=feedback,
            event_bus=application.event_bus,
        )

        transport = httpx.ASGITransport(app=server.app)

        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://testserver",
        ) as owner:
            async with httpx.AsyncClient(
                transport=transport,
                base_url="https://testserver",
            ) as automation:

                login = await owner.post(
                    "/api/auth/login",
                    json={"password": "test-owner-password"},
                )

                assert login.status_code == 200

                running = asyncio.create_task(
                    engine.run(workflow)
                )

                # Wait until approval is requested
                async with asyncio.timeout(3):
                    while not approval.list_pending():
                        await asyncio.sleep(0)

                pending = approval.list_pending()

                assert len(pending) == 1
                request = pending[0]

                assert request.step_id == "SEC-PROTECTED"
                assert request.decision == ApprovalDecision.PENDING

                # Nothing executes before approval
                assert calls == []
                assert kb.count_tasks() == 0
                assert not running.done()

                if decision != "timeout":
                    response = await owner.get("/api/approvals")

                    assert response.status_code == 200

                    assert response.json()["pending"][0][
                        "request_id"
                    ] == request.request_id

                    # Automation cannot approve its own operation
                    denied = await automation.post(
                        f"/api/approvals/{request.request_id}/grant",
                        headers={"X-API-Key": key},
                    )

                    assert denied.status_code == 403
                    assert calls == []
                    assert request.decision == ApprovalDecision.PENDING

                    # Owner resolves request
                    resolved = await owner.post(
                        f"/api/approvals/{request.request_id}/{decision}"
                    )

                    assert resolved.status_code == 200

                result = await asyncio.wait_for(
                    running,
                    timeout=5,
                )

                assert approval.list_pending() == []
                assert request.resolved_at is not None

                if decision == "grant":
                    assert result.success is True, result.error
                    assert request.decision == ApprovalDecision.GRANTED

                    assert calls == ["protected", "dependent"]
                    assert kb.count_tasks() == 2

                    assert list(result.results) == [
                        "SEC-PROTECTED",
                        "SEC-DEPENDENT",
                    ]

                else:
                    assert result.success is False
                    assert request.decision == ApprovalDecision.REJECTED
                    assert calls == []
                    assert result.results == {}
                    assert kb.count_tasks() == 0

                    # Late approval must not resurrect the request
                    await owner.post(
                        f"/api/approvals/{request.request_id}/grant"
                    )

                    assert request.decision == ApprovalDecision.REJECTED
                    assert calls == []

                # Approval decision is persisted
                records = feedback.get_for_task("SEC-PROTECTED")

                approval_records = [
                    record
                    for record in records
                    if record.source == "approval"
                ]

                assert len(approval_records) == 1

                assert approval_records[0].is_correct is (
                    decision == "grant"
                )

    finally:
        if running is not None and not running.done():
            running.cancel()
            await asyncio.gather(
                running,
                return_exceptions=True,
            )

        await application.stop()

    assert application.running is False
