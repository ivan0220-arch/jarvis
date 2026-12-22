import pytest

from jarvis.gateway.api.auth import get_session_secret_key


def test_session_secret_missing(monkeypatch):
    monkeypatch.delenv("JARVIS_SECRET_KEY", raising=False)

    with pytest.raises(RuntimeError, match="JARVIS_SECRET_KEY"):
        get_session_secret_key()


@pytest.mark.parametrize(
    "secret",
    ["", "   ", "change-me-in-production"],
)
def test_session_secret_insecure(monkeypatch, secret):
    monkeypatch.setenv("JARVIS_SECRET_KEY", secret)

    with pytest.raises(RuntimeError, match="JARVIS_SECRET_KEY"):
        get_session_secret_key()


def test_session_secret_valid(monkeypatch):
    secret = "valid-test-secret-for-session-security"
    monkeypatch.setenv("JARVIS_SECRET_KEY", secret)

    assert get_session_secret_key() == secret


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, True),
        ("1", True),
        ("0", False),
    ],
)
def test_session_cookie_secure(monkeypatch, value, expected):
    from jarvis.gateway.api.auth import get_session_cookie_secure

    if value is None:
        monkeypatch.delenv("JARVIS_COOKIE_SECURE", raising=False)
    else:
        monkeypatch.setenv("JARVIS_COOKIE_SECURE", value)

    assert get_session_cookie_secure() is expected


@pytest.mark.parametrize("value", ["", "true", "2"])
def test_session_cookie_invalid_config(monkeypatch, value):
    from jarvis.gateway.api.auth import get_session_cookie_secure

    monkeypatch.setenv("JARVIS_COOKIE_SECURE", value)

    with pytest.raises(RuntimeError, match="JARVIS_COOKIE_SECURE"):
        get_session_cookie_secure()


def test_session_login_logout(monkeypatch):
    from fastapi.testclient import TestClient
    from jarvis.gateway.api import server
    from jarvis.gateway.api.auth import get_session_cookie_secure

    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")
    monkeypatch.setenv("JARVIS_PASSWORD", "test-session-password")

    with TestClient(
        server.app,
        base_url="https://testserver",
    ) as client:
        assert client.get("/api/tools").status_code == 401

        response = client.post(
            "/api/auth/login",
            json={"password": "test-session-password"},
        )

        assert response.status_code == 200

        cookie = response.headers["set-cookie"].lower()

        assert "jarvis_session=" in cookie
        assert "httponly" in cookie
        assert "samesite=lax" in cookie
        assert "max-age=604800" in cookie
        assert ("secure" in cookie) is get_session_cookie_secure()

        assert client.get("/api/tools").status_code == 200

        response = client.post("/api/auth/logout")
        assert response.status_code == 200

        assert client.get("/api/tools").status_code == 401


@pytest.mark.parametrize(
    "secret",
    [
        "generate_with_python_secrets",
        "  generate_with_python_secrets  ",
        "GENERATE_WITH_PYTHON_SECRETS",
        "CHANGE-ME-IN-PRODUCTION",
    ],
)
def test_session_secret_placeholder(monkeypatch, secret):
    monkeypatch.setenv("JARVIS_SECRET_KEY", secret)

    with pytest.raises(RuntimeError, match="JARVIS_SECRET_KEY"):
        get_session_secret_key()
