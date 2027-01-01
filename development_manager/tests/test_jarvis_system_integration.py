import asyncio
import socket
import threading
import time

import pytest
import uvicorn

from development_manager.agents.agent_registry import AgentRegistry
from development_manager.agents.architect_agent import ArchitectAgent
from development_manager.agents.developer_agent import DeveloperAgent
from development_manager.agents.security_agent import SecurityAgent
from development_manager.agents.testing_agent import TestingAgent
from development_manager.core.application import Application
from development_manager.core.orchestrator_component import OrchestratorComponent
from development_manager.core.tool import ToolRegistry
from development_manager.knowledge.feedback_store import FeedbackStore
from development_manager.knowledge.knowledge_base import KnowledgeBase
from development_manager.security.approval_system import ApprovalSystem
from development_manager.tools import register_all_tools
from jarvis.gateway.api.websocket import WebSocketManager


def test_jarvis_complete_system(tmp_path, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")

    from jarvis.gateway.api import server

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")
    monkeypatch.setenv("JARVIS_PASSWORD", "integration-owner-password")

    # Isolated project
    main_file = tmp_path / "main.py"
    main_file.write_text("answer = 42\n", encoding="utf-8")

    (tmp_path / "consumer.py").write_text(
        "import main\n",
        encoding="utf-8",
    )

    original = main_file.read_bytes()

    kb = KnowledgeBase(tmp_path / "integration.sqlite3")
    feedback = FeedbackStore(tmp_path / "feedback.sqlite3")

    approval = ApprovalSystem(
        default_timeout=10.0,
        auto_approve=False,
        feedback_store=feedback,
    )

    tools = ToolRegistry()

    register_all_tools(
        tools,
        approval_system=approval,
    )

    registry = AgentRegistry()
    registry.register(ArchitectAgent(tools=tools))
    registry.register(DeveloperAgent(tools=tools))
    registry.register(SecurityAgent(tools=tools))
    registry.register(TestingAgent(tools=tools))

    component = OrchestratorComponent(registry)

    application = Application()
    application.registry.register(component)

    websocket_manager = WebSocketManager(
        application.event_bus
    )

    # Replace storage and component instances, not implementations
    monkeypatch.setattr(server, "kb", kb)
    monkeypatch.setattr(server, "feedback_store", feedback)
    monkeypatch.setattr(server, "approval_system", approval)
    monkeypatch.setattr(server, "tools", tools)
    monkeypatch.setattr(server, "wf_registry", registry)
    monkeypatch.setattr(server, "wf_orch", component)
    monkeypatch.setattr(server, "wf_app", application)
    monkeypatch.setattr(
        server,
        "websocket_manager",
        websocket_manager,
    )

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)

    port = listener.getsockname()[1]
    base = f"http://127.0.0.1:{port}"

    config = uvicorn.Config(
        server.app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
        lifespan="on",
    )

    api_server = uvicorn.Server(config)
    loop = asyncio.new_event_loop()

    def run_server():
        asyncio.set_event_loop(loop)

        try:
            loop.run_until_complete(
                api_server.serve(sockets=[listener])
            )
        finally:
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    thread = threading.Thread(
        target=run_server,
        daemon=True,
    )

    thread.start()

    try:
        deadline = time.monotonic() + 20

        while not api_server.started:
            assert thread.is_alive()
            assert time.monotonic() < deadline
            time.sleep(0.05)

        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="msedge",
                headless=True,
            )

            try:
                context = browser.new_context()
                page = context.new_page()

                # Authentication
                page.goto(base + "/api/tools")

                assert page.request.get(
                    base + "/api/tools"
                ).status == 401

                login = page.request.post(
                    base + "/api/auth/login",
                    data={"password": "integration-owner-password"},
                )

                assert login.status == 200

                assert page.request.get(
                    base + "/api/tools"
                ).status == 200

                # Connect real authenticated WebSocket
                page.evaluate("""
                    () => {
                        window.integrationEvents = [];
                        window.integrationWsReady = false;

                        window.integrationSocket = new WebSocket(
                            `ws://${location.host}/ws/events`
                        );

                        window.integrationSocket.onopen = () => {
                            window.integrationWsReady = true;
                        };

                        window.integrationSocket.onmessage = event => {
                            window.integrationEvents.push(
                                JSON.parse(event.data)
                            );
                        };
                    }
                """)

                page.wait_for_function(
                    "window.integrationWsReady === true",
                    timeout=10000,
                )

                # First real API workflow
                demo = page.request.post(
                    base + "/api/workflows/demo",
                    timeout=30000,
                )

                assert demo.status == 200

                result = demo.json()

                assert result["success"] is True, result.get("error")

                assert set(result["results"]) == {
                    "ARCH-DEMO",
                    "DEV-DEMO",
                    "SEC-DEMO",
                }

                graph = result["results"]["SEC-DEMO"]["output"]["output"]

                assert graph["affected_count"] == 1
                assert kb.count_tasks() == 3

                # Real background workflow requiring approval
                started = page.request.post(
                    base + "/api/workflows/approval-demo"
                )

                assert started.status == 200
                assert started.json()["status"] == "started"

                deadline = time.monotonic() + 5

                while True:
                    pending_response = page.request.get(
                        base + "/api/approvals"
                    )

                    assert pending_response.status == 200

                    pending = pending_response.json()["pending"]

                    if pending:
                        break

                    assert time.monotonic() < deadline
                    time.sleep(0.05)

                assert len(pending) == 1
                assert pending[0]["step_id"] == "APPROVE-DEMO"

                assert kb.get_task("APPROVE-DEMO") is None

                request_id = pending[0]["request_id"]

                granted = page.request.post(
                    base + f"/api/approvals/{request_id}/grant"
                )

                assert granted.status == 200
                assert granted.json()["status"] == "granted"

                # Wait until actual workflow completion reaches browser
                page.wait_for_function("""
                    window.integrationEvents.some(event =>
                        event.name === 'workflow.completed' &&
                        event.payload.workflow_id === 'APPROVAL-WF-001'
                    )
                """, timeout=15000)

                # Persistent results
                reopened = KnowledgeBase(kb.db_path)

                assert reopened.count_tasks() == 4

                expected_tasks = {
                    "ARCH-DEMO",
                    "DEV-DEMO",
                    "SEC-DEMO",
                    "APPROVE-DEMO",
                }

                for task_id in expected_tasks:
                    record = reopened.get_task(task_id)

                    assert record is not None
                    assert record.success is True

                tasks = page.request.get(base + "/api/tasks")

                assert tasks.status == 200

                assert expected_tasks.issubset({
                    task["task_id"]
                    for task in tasks.json()["tasks"]
                })

                approval_records = feedback.get_for_task(
                    "APPROVE-DEMO"
                )

                assert any(
                    record.source == "approval" and record.is_correct
                    for record in approval_records
                )

                # WebSocket and EventHistory consistency
                page.wait_for_function("""
                    window.integrationEvents.some(event =>
                        event.name === 'approval.granted'
                    )
                """, timeout=10000)

                received = page.evaluate(
                    "window.integrationEvents"
                )

                workflow_ids = {
                    "DEMO-WF-001",
                    "APPROVAL-WF-001",
                }

                recorded_events = [
                    event
                    for event in application.event_history.get_all()
                    if (
                        event.payload.get("workflow_id") in workflow_ids
                        or event.payload.get("request_id") == request_id
                    )
                ]

                received_events = [
                    event
                    for event in received
                    if (
                        event["payload"].get("workflow_id") in workflow_ids
                        or event["payload"].get("request_id") == request_id
                    )
                ]

                assert len(recorded_events) == 13
                assert len(received_events) == 13

                assert {
                    event.event_id
                    for event in recorded_events
                } == {
                    event["event_id"]
                    for event in received_events
                }

                assert main_file.read_bytes() == original
                assert approval.list_pending() == []

                # Logout
                logout = page.request.post(
                    base + "/api/auth/logout"
                )

                assert logout.status == 200

                assert page.request.get(
                    base + "/api/tools"
                ).status == 401

                page.evaluate(
                    "window.integrationSocket.close(1000)"
                )

                page.wait_for_function(
                    "window.integrationSocket.readyState === WebSocket.CLOSED",
                    timeout=10000,
                )

                async def wait_disconnected():
                    async with asyncio.timeout(5):
                        while websocket_manager.clients:
                            await asyncio.sleep(0.02)

                disconnect_future = asyncio.run_coroutine_threadsafe(
                    wait_disconnected(),
                    loop,
                )

                try:
                    disconnect_future.result(timeout=6)
                finally:
                    if not disconnect_future.done():
                        disconnect_future.cancel()

                context.close()

            finally:
                browser.close()

    finally:
        api_server.should_exit = True
        thread.join(timeout=20)
        listener.close()

    assert not thread.is_alive()
    assert application.running is False
    assert not websocket_manager.clients
    assert not websocket_manager.subscriptions

    for agent in registry:
        assert agent.state.value == "stopped"
        assert agent.active_task_count == 0
