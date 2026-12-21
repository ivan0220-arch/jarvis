import pytest
from fastapi.testclient import TestClient

from jarvis.gateway.api.server import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_agents_status(client):
    """4 агента зарегистрированы, у каждого есть name и label."""
    response = client.get("/api/agents/status")
    assert response.status_code == 200
    data = response.json()
    agents = data["agents"]

    assert len(agents) == 4
    names = [a["name"] for a in agents]
    assert "Architect Agent" in names
    assert "Developer Agent" in names
    assert "Testing Agent" in names
    assert "Security Agent" in names

    for a in agents:
        assert "state" in a
        assert "label" in a


def test_command_endpoint(client):
    """POST /api/command возвращает ответ JARVIS."""
    response = client.post("/api/command", json={"text": "статус"})
    assert response.status_code == 200
    data = response.json()

    assert data["success"] is True
    assert "response" in data
    assert isinstance(data["response"], str)


def test_command_empty(client):
    """Пустая команда — 200 с ответом 'Введите команду'."""
    response = client.post("/api/command", json={"text": ""})
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is False
    assert data["recognized"] is False
    assert data["exit_requested"] is False
    assert data["error"] == data["response"]