import pytest
from unittest.mock import Mock
from fastapi.testclient import TestClient

from jarvis.gateway.api import server


@pytest.fixture
def api_client(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")

    tracker = Mock()
    tracker.total_cost.return_value = 0.0
    tracker.total_tokens.return_value = {"tokens_in": 0, "tokens_out": 0}
    tracker.stats_by_agent.return_value = []

    monkeypatch.setattr(server, "token_tracker", tracker)

    client = TestClient(server.app)

    try:
        yield client, tracker
    finally:
        client.close()


@pytest.mark.parametrize(
    "days",
    [-1, 0, 366, 50000, "invalid", "1.5"],
)
def test_usage_stats_rejects_invalid_days(api_client, days):
    client, tracker = api_client

    response = client.get(
        "/api/usage/stats",
        params={"days": days},
    )

    assert response.status_code == 422
    assert tracker.mock_calls == []


@pytest.mark.parametrize("days", [1, 7, 365])
def test_usage_stats_accepts_valid_days(api_client, days):
    client, tracker = api_client

    response = client.get(
        "/api/usage/stats",
        params={"days": days},
    )

    assert response.status_code == 200
    assert response.json()["days"] == days

    tracker.total_cost.assert_called_once_with(days=days)
    tracker.total_tokens.assert_called_once_with(days=days)
    tracker.stats_by_agent.assert_called_once_with(days=days)


def test_usage_stats_default_days(api_client):
    client, tracker = api_client

    response = client.get("/api/usage/stats")

    assert response.status_code == 200
    assert response.json()["days"] == 7
    tracker.total_cost.assert_called_once_with(days=7)


@pytest.mark.parametrize(
    "endpoint,payload",
    [
        ("/api/command", {"text": "x" * 10001}),
        ("/api/command", {"text": "status", "extra": True}),
        ("/api/command", {"text": 123}),
        ("/api/command", {}),
        ("/api/auth/login", {"password": "x" * 1025}),
        ("/api/auth/login", {"password": "test", "extra": True}),
        ("/api/auth/login", {"password": 123}),
        ("/api/auth/login", {}),
        (
            "/api/tools/echo",
            {"arguments": {str(i): i for i in range(101)}},
        ),
        ("/api/tools/echo", {"arguments": {}, "extra": True}),
        ("/api/tools/echo", {"arguments": None}),
        ("/api/tools/echo", {"arguments": []}),
    ],
)
def test_invalid_request_body(api_client, monkeypatch, endpoint, payload):
    from unittest.mock import AsyncMock
    from development_manager.core.tool import ToolResult

    client, _ = api_client

    engine = Mock(side_effect=RuntimeError("Unexpected engine call"))
    login = Mock(return_value=(True, 0, False))
    execute = AsyncMock(
        return_value=ToolResult(tool="echo", success=True, output={})
    )

    monkeypatch.setattr(server, "_get_jarvis", engine)
    monkeypatch.setattr(server.login_limiter, "attempt", login)
    monkeypatch.setattr(server.tools, "execute", execute)

    response = client.post(endpoint, json=payload)

    assert response.status_code == 422

    engine.assert_not_called()
    login.assert_not_called()
    execute.assert_not_called()


SECRET_MARKER = "private-marker-for-validation-test"


@pytest.mark.parametrize(
    "method,endpoint,kwargs",
    [
        (
            "POST",
            "/api/auth/login",
            {"json": {"password": SECRET_MARKER * 100}},
        ),
        (
            "POST",
            "/api/auth/login",
            {"json": {"password": [SECRET_MARKER]}},
        ),
        (
            "POST",
            "/api/command",
            {"json": {"text": {"value": SECRET_MARKER}}},
        ),
        (
            "GET",
            "/api/usage/stats",
            {"params": {"days": SECRET_MARKER}},
        ),
        (
            "POST",
            "/api/command",
            {"json": {"text": "status", SECRET_MARKER: True}},
        ),
        (
            "POST",
            "/api/auth/login",
            {
                "content": '{"password":"' + SECRET_MARKER + '",}',
                "headers": {"Content-Type": "application/json"},
            },
        ),
    ],
)
def test_validation_error_does_not_expose_input(
    api_client, method, endpoint, kwargs
):
    client, _ = api_client

    response = client.request(method, endpoint, **kwargs)

    assert response.status_code == 422
    assert SECRET_MARKER not in response.text

    details = response.json()["detail"]

    assert isinstance(details, list)
    assert details

    for error in details:
        assert "input" not in error
        assert "ctx" not in error
        assert "loc" in error
        assert "msg" in error
        assert "type" in error


@pytest.mark.parametrize(
    "mode",
    ["fixed", "incorrect_length", "streamed"],
)
def test_api_rejects_oversized_body(api_client, monkeypatch, mode):
    from unittest.mock import AsyncMock
    from development_manager.core.tool import ToolResult

    client, _ = api_client

    execute = AsyncMock(
        return_value=ToolResult(tool="echo", success=True, output={})
    )
    monkeypatch.setattr(server.tools, "execute", execute)

    limit = 1024 * 1024
    prefix = b'{"arguments":{}}'
    body = prefix + b" " * (limit + 1 - len(prefix))

    headers = {"Content-Type": "application/json"}
    content = body

    if mode == "incorrect_length":
        headers["Content-Length"] = "16"
    elif mode == "streamed":
        content = iter([body[:500000], body[500000:]])

    response = client.post(
        "/api/tools/echo",
        content=content,
        headers=headers,
    )

    assert response.status_code == 413
    execute.assert_not_called()


def test_api_accepts_body_at_limit(api_client, monkeypatch):
    from unittest.mock import AsyncMock
    from development_manager.core.tool import ToolResult

    client, _ = api_client

    execute = AsyncMock(
        return_value=ToolResult(tool="echo", success=True, output={})
    )
    monkeypatch.setattr(server.tools, "execute", execute)

    limit = 1024 * 1024
    prefix = b'{"arguments":{}}'
    body = prefix + b" " * (limit - len(prefix))

    response = client.post(
        "/api/tools/echo",
        content=body,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 200
    execute.assert_awaited_once()
