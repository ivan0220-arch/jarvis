from development_manager.core.tool import ToolRegistry
from development_manager.security.approval_system import ApprovalSystem
from jarvis.core.engine import JarvisEngine
from jarvis.gateway.api import server


def test_api_tools_share_approval_system():
    tool = server.tools.get("windows_client")

    assert tool.approval_system is server.approval_system


def test_engine_accepts_shared_registry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    registry = ToolRegistry()

    engine = JarvisEngine(tools=registry)

    assert engine.tools is registry
    assert engine.tool_bridge.tools is registry
    assert registry.names() == ()


def test_api_command_engine_uses_shared_registry(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(server, "_jarvis_instance", None)

    engine = server._get_jarvis()

    assert engine.tools is server.tools
    assert engine.tool_bridge.tools is server.tools


def test_standalone_engine_requires_approval_system(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)

    engine = JarvisEngine()

    tool = engine.tools.get("windows_client")

    assert tool.approval_system is None


def test_explicit_manual_mode_overrides_environment(monkeypatch):
    monkeypatch.setenv("DM_AUTO_APPROVE", "1")

    approval = ApprovalSystem(auto_approve=False)

    assert approval.auto_approve is False


import asyncio
import pytest
import httpx

from jarvis.gateway.api import auth
from jarvis.gateway.api.api_keys import ApiKeyStore

from development_manager.core.tool import Tool, ToolResult
from development_manager.security.approval_system import ApprovalDecision


@pytest.mark.parametrize("channel", ["tool", "command"])
@pytest.mark.parametrize("action", ["grant", "reject"])
async def test_end_to_end_manual_approval(
    tmp_path, monkeypatch, channel, action
):
    monkeypatch.chdir(tmp_path)

    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")
    monkeypatch.setenv("JARVIS_PASSWORD", "test-owner-password")

    approval = ApprovalSystem(
        default_timeout=5,
        auto_approve=False,
    )

    registry = ToolRegistry()
    executed = []
    entered = asyncio.Event()

    class ApprovalProbe(Tool):
        name = "approval_probe"

        async def run(self, request):
            entered.set()

            decision = await approval.request(
                reason="Test critical operation"
            )

            if decision != ApprovalDecision.GRANTED:
                return ToolResult(
                    tool=self.name,
                    success=False,
                    error="Approval rejected",
                )

            executed.append(True)

            return ToolResult(
                tool=self.name,
                success=True,
                output={"executed": True},
            )

    registry.register(ApprovalProbe())

    monkeypatch.setattr(server, "tools", registry)
    monkeypatch.setattr(server, "approval_system", approval)
    monkeypatch.setattr(server, "_jarvis_instance", None)

    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    key = store.create("automation")

    monkeypatch.setattr(
        auth,
        "get_api_key_store",
        lambda: store,
    )

    transport = httpx.ASGITransport(app=server.app)

    async with httpx.AsyncClient(
        transport=transport,
        base_url="https://testserver",
    ) as automation:
        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://testserver",
        ) as owner:

            login = await owner.post(
                "/api/auth/login",
                json={"password": "test-owner-password"},
            )

            assert login.status_code == 200

            headers = {"X-API-Key": key}

            if channel == "tool":
                task = asyncio.create_task(
                    automation.post(
                        "/api/tools/approval_probe",
                        json={"arguments": {}},
                        headers=headers,
                    )
                )
            else:
                task = asyncio.create_task(
                    automation.post(
                        "/api/command",
                        json={"text": "инструмент approval_probe"},
                        headers=headers,
                    )
                )

            try:
                await asyncio.wait_for(entered.wait(), timeout=3)

                pending = await owner.get("/api/approvals")

                assert pending.status_code == 200

                requests = pending.json()["pending"]

                assert len(requests) == 1
                assert executed == []

                request_id = requests[0]["request_id"]

                denied = await automation.post(
                    f"/api/approvals/{request_id}/grant",
                    headers=headers,
                )

                assert denied.status_code == 403
                assert executed == []

                resolved = await owner.post(
                    f"/api/approvals/{request_id}/{action}",
                )

                assert resolved.status_code == 200

                response = await asyncio.wait_for(task, timeout=3)

                assert response.status_code == 200
                assert response.json()["success"] is (action == "grant")

                if action == "grant":
                    assert executed == [True]
                else:
                    assert executed == []

                assert approval.list_pending() == []

            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(
                        task,
                        return_exceptions=True,
                    )
