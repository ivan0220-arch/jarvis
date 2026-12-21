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
