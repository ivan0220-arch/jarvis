import uuid
import pytest
from fastapi.testclient import TestClient

from jarvis.gateway.api.server import app, approval_system
from development_manager.security.approval_system import (
    ApprovalRequest,
    ApprovalDecision,
)


@pytest.fixture(scope="module")
def client():
    """Фикстура запускает lifespan (startup и shutdown агентов) на время тестов."""
    with TestClient(app) as c:
        yield c


def test_read_dashboard(client):
    """Проверка, что главная страница отдается корректно."""
    response = client.get("/")
    assert response.status_code == 200
    assert "J.A.R.V.I.S" in response.text


def test_get_tools(client):
    """Проверка, что API возвращает список инструментов."""
    response = client.get("/api/tools")
    assert response.status_code == 200
    data = response.json()
    assert "echo" in data["tools"]
    assert "project_scan" in data["tools"]


def test_run_tool(client):
    """Проверка запуска инструмента echo через API."""
    response = client.post(
        "/api/tools/echo",
        json={"arguments": {"hello": "world"}}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["output"]["arguments"]["hello"] == "world"


def test_run_demo_workflow(client):
    """Проверка запуска демонстрационного workflow (без approval)."""
    response = client.post("/api/workflows/demo")
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert len(data["results"]) == 3
    assert "ARCH-DEMO" in data["results"]
    assert "DEV-DEMO" in data["results"]
    assert "SEC-DEMO" in data["results"]


def test_approval_flow(client):
    """
    Проверка эндпоинтов управления Approval System.
    Мы вручную создаем запрос в системе, чтобы не блокировать тест
    ожиданием фонового workflow.
    """
    # 1. Создаем искусственный запрос на подтверждение
    req_id = str(uuid.uuid4())
    req = ApprovalRequest(
        request_id=req_id,
        reason="Test Approval Request",
        step_id="TEST-STEP-001",
    )
    # Добавляем напрямую в хранилище (эмуляция того, что агент запросил approval)
    approval_system._requests[req_id] = req

    # 2. Проверяем, что запрос появился в списке ожидающих
    response = client.get("/api/approvals")
    assert response.status_code == 200
    pending = response.json()["pending"]
    
    # Ищем наш запрос в списке
    our_request = next((p for p in pending if p["request_id"] == req_id), None)
    assert our_request is not None
    assert our_request["reason"] == "Test Approval Request"

    # 3. Одобряем запрос через API
    response = client.post(f"/api/approvals/{req_id}/grant")
    assert response.status_code == 200
    assert response.json()["status"] == "granted"

    # 4. Проверяем, что запрос исчез из списка ожидающих
    response = client.get("/api/approvals")
    pending_after = response.json()["pending"]
    assert not any(p["request_id"] == req_id for p in pending_after)

    # 5. Проверяем, что решение зафиксировалось в объекте
    resolved_req = approval_system.get(req_id)
    assert resolved_req is not None
    assert resolved_req.decision == ApprovalDecision.GRANTED


@pytest.fixture
def command_engine(tmp_path, monkeypatch):
    from jarvis.core.engine import JarvisEngine
    from jarvis.gateway.api import server

    with monkeypatch.context() as context:
        context.chdir(tmp_path)
        engine = JarvisEngine()

    monkeypatch.setattr(server, "_get_jarvis", lambda: engine)

    return engine


def test_api_command_status(client, command_engine):
    response = client.post(
        "/api/command",
        json={"text": "статус"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "J.A.R.V.I.S" in data["response"]


def test_api_command_echo(client, command_engine):
    response = client.post(
        "/api/command",
        json={"text": "инструмент echo hello=world"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "echo" in data["response"]
    assert "world" in data["response"]
    assert "Ошибка" not in data["response"]


def test_api_command_unknown(client, command_engine):
    response = client.post(
        "/api/command",
        json={"text": "несуществующая команда"},
    )

    assert response.status_code == 200
    assert response.json()["response"] == "Команда не распознана."


def test_api_command_empty(client, command_engine):
    response = client.post(
        "/api/command",
        json={"text": ""},
    )

    assert response.status_code == 200
    assert response.json()["response"] == "Введите команду."



@pytest.mark.parametrize(
    "command,success,recognized,exiting,expected",
    [
        ("статус", True, True, False, "J.A.R.V.I.S"),
        ("выход", True, True, True, "Завершение работы"),
        ("", False, False, False, "Введите команду"),
        ("несуществующая команда", False, False, False, "Команда не распознана"),
        ("инструмент nonexistent_test_tool", False, True, False, "Ошибка"),
        ("инструмент echo message=Ошибка", True, True, False, "echo"),
        ("запомни", False, True, False, "Формат"),
    ],
)
def test_api_structured_command_outcome(
    client, command_engine, command,
    success, recognized, exiting, expected,
):
    response = client.post(
        "/api/command",
        json={"text": command},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["success"] is success
    assert data["recognized"] is recognized
    assert data["exit_requested"] is exiting
    assert (data["error"] is None) is success
    assert expected in data["response"]


def test_api_command_engine_exception(client, monkeypatch):
    from jarvis.gateway.api import server

    def failing_engine():
        raise RuntimeError("Engine unavailable")

    monkeypatch.setattr(server, "_get_jarvis", failing_engine)

    response = client.post(
        "/api/command",
        json={"text": "статус"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["success"] is False
    assert data["recognized"] is False
    assert data["exit_requested"] is False
    assert "Engine unavailable" in data["error"]
    assert isinstance(data["response"], str)


@pytest.mark.parametrize(
    "action,expired,expected,event_type",
    [
        ("grant", False, "granted", "APPROVAL_GRANTED"),
        ("reject", False, "rejected", "APPROVAL_REJECTED"),
        ("grant", True, "rejected", "APPROVAL_REJECTED"),
    ],
)
def test_approval_event_matches_decision(
    client, monkeypatch, action, expired, expected, event_type
):
    from unittest.mock import AsyncMock
    from time import monotonic
    from jarvis.gateway.api import server

    req_id = str(uuid.uuid4())
    req = ApprovalRequest(
        request_id=req_id,
        reason="Approval event regression test",
    )

    monkeypatch.setitem(approval_system._requests, req_id, req)
    monkeypatch.setitem(
        approval_system._deadlines,
        req_id,
        monotonic() + (-10 if expired else 300),
    )

    publish = AsyncMock()
    monkeypatch.setattr(server.wf_app.event_bus, "publish", publish)

    response = client.post(f"/api/approvals/{req_id}/{action}")

    assert response.status_code == 200
    assert response.json()["status"] == expected
    assert req.decision.value == expected

    publish.assert_awaited_once()
    event = publish.await_args.args[0]
    assert event.name == getattr(server.EventType, event_type).value
    assert event.payload["request_id"] == req_id

    resolved_at = req.resolved_at

    for repeated_action in ("grant", "reject"):
        response = client.post(
            f"/api/approvals/{req_id}/{repeated_action}"
        )
        assert response.status_code == 200
        assert response.json()["status"] == expected

    assert req.resolved_at == resolved_at
    publish.assert_awaited_once()


@pytest.mark.parametrize("action", ["grant", "reject"])
def test_approval_unknown_request(client, action):
    response = client.post(
        f"/api/approvals/{uuid.uuid4()}/{action}"
    )
    assert response.status_code == 404


def test_api_tool_masks_sensitive_output(client):
    secret = "private-tool-secret-123"

    response = client.post(
        "/api/tools/echo",
        json={
            "arguments": {
                "password": secret,
                "nested": {"api_key": secret},
                "count": 42,
            }
        },
    )

    assert response.status_code == 200

    data = response.json()
    arguments = data["output"]["arguments"]

    assert arguments["password"] == "***"
    assert arguments["nested"]["api_key"] == "***"
    assert arguments["count"] == 42
    assert secret not in response.text


def test_api_command_masks_exception(client, monkeypatch):
    from jarvis.gateway.api import server

    secret = "private-command-exception-123"

    def failing_engine():
        raise RuntimeError(f"X-API-Key: {secret}")

    monkeypatch.setattr(server, "_get_jarvis", failing_engine)

    response = client.post(
        "/api/command",
        json={"text": "test"},
    )

    assert response.status_code == 200
    assert response.json()["success"] is False
    assert secret not in response.text


def test_api_command_masks_outcome(client, monkeypatch):
    from types import SimpleNamespace
    from jarvis.gateway.api import server

    secret = "jvs_abcdefghijklmnopqrstuvwxyz123456"

    async def execute(text):
        return SimpleNamespace(
            success=False,
            response=f"Tool failed: {secret}",
            error=f"Invalid key: {secret}",
            recognized=True,
            exit_requested=False,
        )

    engine = SimpleNamespace(
        async_process_command_result=execute,
    )

    monkeypatch.setattr(server, "_get_jarvis", lambda: engine)

    response = client.post(
        "/api/command",
        json={"text": "test"},
    )

    assert response.status_code == 200
    assert secret not in response.text
    assert response.json()["recognized"] is True


def test_api_approval_masks_sensitive_reason(client, monkeypatch):
    secret = "jvs_abcdefghijklmnopqrstuvwxyz123456"
    req_id = str(uuid.uuid4())

    req = ApprovalRequest(
        request_id=req_id,
        reason=f"Confirm operation: {secret}",
    )

    monkeypatch.setitem(
        approval_system._requests,
        req_id,
        req,
    )

    response = client.get("/api/approvals")

    assert response.status_code == 200

    item = next(
        p for p in response.json()["pending"]
        if p["request_id"] == req_id
    )

    assert secret not in item["reason"]
    assert secret in req.reason


def test_api_tasks_masks_sensitive_data(client, monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from jarvis.gateway.api import server

    secret = "jvs_abcdefghijklmnopqrstuvwxyz123456"

    task = SimpleNamespace(
        task_id="TEST-SECURITY",
        agent="Testing Agent",
        description=f"Task with key {secret}",
        success=False,
        error=f"Invalid key {secret}",
        created_at=datetime.now(timezone.utc),
    )

    monkeypatch.setattr(
        server,
        "kb",
        SimpleNamespace(list_recent=lambda limit: [task]),
    )

    response = client.get("/api/tasks")

    assert response.status_code == 200
    assert secret not in response.text
    assert response.json()["tasks"][0]["task_id"] == "TEST-SECURITY"
    assert secret in task.description


def test_api_logs_error_masks_secret(client, monkeypatch):
    from jarvis.gateway.api import server

    secret = "private-log-error-123"

    class BrokenLogPath:
        def __truediv__(self, value):
            return self

        def is_file(self):
            return True

        def open(self, *args, **kwargs):
            raise OSError(f"password={secret}")

    monkeypatch.setattr(
        server,
        "Path",
        lambda *args: BrokenLogPath(),
    )

    response = client.get("/api/logs")

    assert response.status_code == 200
    assert response.json()["count"] == 0
    assert secret not in response.text


def test_api_workflow_masks_result(client, monkeypatch):
    from types import SimpleNamespace
    from jarvis.gateway.api import server

    secret = "private-workflow-secret-123"

    async def run(workflow):
        return SimpleNamespace(
            to_dict=lambda: {
                "workflow_id": workflow.workflow_id,
                "success": True,
                "started_at": "2026-12-24T00:00:00+00:00",
                "completed_at": "2026-12-24T00:00:01+00:00",
                "error": None,
                "results": {
                    "TEST-STEP": {
                        "agent": "Testing Agent",
                        "success": True,
                        "output": {
                            "password": secret,
                            "count": 42,
                        },
                        "error": None,
                    },
                },
            }
        )

    monkeypatch.setattr(
        server,
        "WorkflowEngine",
        lambda *args, **kwargs: SimpleNamespace(run=run),
    )

    response = client.post("/api/workflows/demo")

    assert response.status_code == 200
    assert secret not in response.text

    output = response.json()["results"]["TEST-STEP"]["output"]
    assert output["count"] == 42
    assert output["password"] == "***"


async def test_background_workflow_masks_console(
    monkeypatch, capsys
):
    from types import SimpleNamespace
    from jarvis.gateway.api import server

    secret = "private-background-secret-123"

    async def run(workflow):
        return SimpleNamespace(
            success=False,
            error=f"password={secret}",
        )

    monkeypatch.setattr(
        server,
        "WorkflowEngine",
        lambda *args, **kwargs: SimpleNamespace(run=run),
    )

    await server._run_approval_workflow()

    output = capsys.readouterr().out

    assert secret not in output
    assert "Workflow finished" in output
