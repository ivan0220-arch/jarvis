import httpx
import pytest

from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from jarvis.gateway.api.auth import AuthMiddleware


TOKEN = "a" * 64
IDENTITY = "b" * 32

LIVE = "/api/health/live"
READY = "/api/health/ready"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")

    monkeypatch.setenv(
        "JARVIS_RUNTIME_HEALTH_TOKEN", TOKEN
    )

    monkeypatch.setenv(
        "JARVIS_RUNTIME_INSTANCE_ID", IDENTITY
    )

    application = FastAPI()

    @application.get(LIVE)
    async def live():
        return {"status": "alive"}

    @application.get(READY)
    async def ready():
        return {"status": "ready"}

    @application.get("/api/private")
    async def private():
        return {"protected": True}

    application.add_middleware(AuthMiddleware)

    application.add_middleware(
        SessionMiddleware,
        secret_key="test-session-secret",
    )

    return application


@pytest.mark.parametrize(
    "path,credential,ip,method,expected",
    [
        (LIVE, TOKEN, "127.0.0.1", "GET", 200),
        (READY, TOKEN, "127.0.0.1", "GET", 200),
        (LIVE, "c" * 64, "127.0.0.1", "GET", 401),
        (LIVE, None, "127.0.0.1", "GET", 401),
        (LIVE, TOKEN, "192.0.2.1", "GET", 401),
        ("/api/private", TOKEN, "127.0.0.1", "GET", 401),
        (LIVE, TOKEN, "127.0.0.1", "POST", 401),
        (LIVE, (TOKEN, TOKEN), "127.0.0.1", "GET", 401),
    ],
)
async def test_health_authorization(
    app, path, credential, ip, method, expected
):
    headers = []

    if isinstance(credential, tuple):
        headers = [
            ("X-Jarvis-Health-Token", value)
            for value in credential
        ]
    elif credential is not None:
        headers = [
            ("X-Jarvis-Health-Token", credential)
        ]

    transport = httpx.ASGITransport(
        app=app,
        client=(ip, 12345),
    )

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://127.0.0.1",
    ) as client:
        response = await client.request(
            method, path, headers=headers
        )

    assert response.status_code == expected

    if expected == 200:
        assert response.headers["X-Jarvis-Instance-ID"] == IDENTITY
    else:
        assert "X-Jarvis-Instance-ID" not in response.headers


@pytest.mark.parametrize("variable", [
    "JARVIS_RUNTIME_HEALTH_TOKEN",
    "JARVIS_RUNTIME_INSTANCE_ID",
])
async def test_missing_runtime_configuration(
    app, monkeypatch, variable
):
    monkeypatch.delenv(variable)

    transport = httpx.ASGITransport(
        app=app,
        client=("127.0.0.1", 12345),
    )

    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://127.0.0.1",
    ) as client:
        response = await client.get(
            LIVE,
            headers={"X-Jarvis-Health-Token": TOKEN},
        )

    assert response.status_code == 401
    assert "X-Jarvis-Instance-ID" not in response.headers
