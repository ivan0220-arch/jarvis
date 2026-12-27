import asyncio
import pytest

from types import SimpleNamespace
from unittest.mock import AsyncMock
from fastapi.testclient import TestClient

from jarvis.gateway.api import server
from development_manager.core.contracts import HealthStatus, ComponentState


@pytest.fixture
def health_client(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")
    monkeypatch.setattr(
        server.app.state, "api_ready", True, raising=False
    )

    application = SimpleNamespace(
        running=True,
        initialized=True,
        health_check=AsyncMock(return_value={
            "orchestrator": HealthStatus(
                healthy=True,
                state=ComponentState.RUNNING,
            ),
        }),
    )

    monkeypatch.setattr(server, "wf_app", application)

    client = TestClient(server.app)

    try:
        yield client, application
    finally:
        client.close()


def test_liveness_independent_of_application(health_client):
    client, application = health_client
    application.running = False

    response = client.get("/api/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}

    application.health_check.assert_not_called()


def test_ready_application(health_client):
    client, application = health_client

    response = client.get("/api/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}

    application.health_check.assert_awaited_once()


@pytest.mark.parametrize(
    "flag",
    ["api_ready", "running", "initialized"],
)
def test_incomplete_startup_is_not_ready(health_client, monkeypatch, flag):
    client, application = health_client

    if flag == "api_ready":
        server.app.state.api_ready = False
    else:
        setattr(application, flag, False)

    response = client.get("/api/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}

    application.health_check.assert_not_called()


@pytest.mark.parametrize(
    "statuses",
    [
        {},
        {
            "orchestrator": HealthStatus(
                healthy=False,
                state=ComponentState.FAILED,
            ),
        },
        {
            "orchestrator": HealthStatus(
                healthy=True,
                state=ComponentState.READY,
            ),
        },
    ],
)
def test_unhealthy_components_are_not_ready(health_client, statuses):
    client, application = health_client
    application.health_check.return_value = statuses

    response = client.get("/api/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}


def test_health_check_error_does_not_expose_details(health_client):
    client, application = health_client

    application.health_check.side_effect = RuntimeError(
        "private-health-error"
    )

    response = client.get("/api/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
    assert "private-health-error" not in response.text


def test_health_check_timeout(health_client, monkeypatch):
    client, application = health_client
    cancelled = []

    monkeypatch.setattr(
        server, "HEALTH_CHECK_TIMEOUT_SECONDS", 0.02, raising=False
    )

    async def slow():
        try:
            await asyncio.sleep(0.2)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

        return {}

    application.health_check = slow

    response = client.get("/api/health/ready")

    assert response.status_code == 503
    assert cancelled == [True]


def test_real_api_lifecycle_health(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")

    with TestClient(server.app) as client:
        assert client.get("/api/health/live").status_code == 200
        assert client.get("/api/health/ready").status_code == 200

    client = TestClient(server.app)

    try:
        assert client.get("/api/health/live").status_code == 200
        assert client.get("/api/health/ready").status_code == 503
    finally:
        client.close()


def test_readiness_detects_stopped_agent(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")

    with TestClient(server.app) as client:
        assert client.get("/api/health/ready").status_code == 200

        agent = next(iter(server.wf_registry))
        client.portal.call(agent.stop)

        response = client.get("/api/health/ready")

        assert response.status_code == 503


def test_readiness_detects_unhealthy_running_agent(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")

    with TestClient(server.app) as client:
        agent = next(iter(server.wf_registry))

        monkeypatch.setattr(
            agent,
            "health_check",
            AsyncMock(return_value=HealthStatus(
                healthy=False,
                state=ComponentState.RUNNING,
            )),
        )

        response = client.get("/api/health/ready")

        assert response.status_code == 503


@pytest.mark.parametrize(
    "endpoint",
    ["/api/health/live", "/api/health/ready"],
)
def test_health_endpoint_requires_auth(monkeypatch, endpoint):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")

    client = TestClient(server.app)

    try:
        response = client.get(endpoint)
        assert response.status_code == 401
    finally:
        client.close()


@pytest.mark.parametrize(
    "endpoint",
    ["/api/health/live", "/api/health/ready"],
)
def test_health_openapi_contract(endpoint):
    responses = server.app.openapi()["paths"][endpoint]["get"]["responses"]

    assert "200" in responses
    assert "401" in responses

    if endpoint.endswith("/ready"):
        assert "503" in responses
        schema = responses["503"]["content"]["application/json"]["schema"]

        assert schema["$ref"].endswith("/ReadinessResponse")
