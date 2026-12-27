import pytest
from fastapi.testclient import TestClient

from jarvis.gateway.api.server import app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")
    monkeypatch.setenv("JARVIS_PASSWORD", "ui-test-password")

    with TestClient(app) as client:
        yield client


def test_login_uses_local_stylesheet(client):
    response = client.get("/login")

    assert response.status_code == 200
    assert "/assets/tailwind.css" in response.text
    assert "cdn.tailwindcss.com" not in response.text


def test_local_stylesheet_is_public(client):
    response = client.get("/assets/tailwind.css")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert response.headers["x-content-type-options"] == "nosniff"

    assert ".hidden{" in response.text
    assert ".flex{" in response.text


def test_stylesheet_does_not_expose_protected_api(client):
    response = client.get(
        "/assets/tailwind.css",
        follow_redirects=False,
    )

    assert response.status_code == 200

    response = client.get(
        "/api/tools",
        follow_redirects=False,
    )

    assert response.status_code == 401


def test_dashboard_uses_local_stylesheet(client):
    response = client.post(
        "/api/auth/login",
        json={"password": "ui-test-password"},
    )

    assert response.status_code == 200

    response = client.get("/")

    assert response.status_code == 200
    assert "/assets/tailwind.css" in response.text
    assert "cdn.tailwindcss.com" not in response.text
