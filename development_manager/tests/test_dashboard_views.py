import pytest
from fastapi.testclient import TestClient

from jarvis.gateway.api.server import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_logs_endpoint(client):
    response = client.get("/api/logs?lines=10")
    assert response.status_code == 200
    data = response.json()
    assert "logs" in data
    assert isinstance(data["logs"], list)
    assert "count" in data


def test_logs_lines_limit(client):
    response = client.get("/api/logs?lines=999999")
    assert response.status_code == 200
    data = response.json()
    assert data["count"] <= 1000


def test_settings_summary(client):
    response = client.get("/api/settings/summary")
    assert response.status_code == 200
    data = response.json()
    assert data["app_name"] == "J.A.R.V.I.S."
    assert "telegram_configured" in data
    assert "deepseek_configured" in data
    assert "github_configured" in data
    assert "tools_count" in data
    # Никаких секретов в ответе
    body = str(data).lower()
    assert "ghp_" not in body
    assert "sk-" not in body