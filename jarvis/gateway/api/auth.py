from __future__ import annotations

import os
import re
import secrets

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, RedirectResponse

from jarvis.gateway.api.api_keys import get_api_key_store


SESSION_KEY = "authenticated"
PUBLIC_PATHS = {"/login", "/api/auth/login", "/assets/tailwind.css"}

def get_session_secret_key() -> str:
    secret_key = os.getenv("JARVIS_SECRET_KEY", "")
    normalized = secret_key.strip().casefold()

    insecure_keys = {
        "",
        "change-me-in-production",
        "generate_with_python_secrets",
    }

    if normalized in insecure_keys:
        raise RuntimeError(
            "JARVIS_SECRET_KEY must be configured securely"
        )

    return secret_key

def get_session_cookie_secure() -> bool:
    value = os.getenv("JARVIS_COOKIE_SECURE", "1")

    if value not in ("0", "1"):
        raise RuntimeError(
            "JARVIS_COOKIE_SECURE must be 0 or 1"
        )

    return value == "1"

def get_password() -> str:
    return os.getenv("JARVIS_PASSWORD", "")


def is_auth_disabled() -> bool:
    return os.getenv("JARVIS_AUTH_DISABLED", "0") == "1"


def check_password(candidate: str) -> bool:
    expected = get_password()

    if not expected:
        return False

    return secrets.compare_digest(
        candidate.encode("utf-8"),
        expected.encode("utf-8"),
    )

RUNTIME_HEALTH_PATHS = frozenset({
    "/api/health/live",
    "/api/health/ready",
})


def runtime_health_identity(request: Request):
    if (
        request.method != "GET"
        or request.url.path not in RUNTIME_HEALTH_PATHS
        or request.client is None
        or request.client.host not in {"127.0.0.1", "::1"}
    ):
        return None

    token = os.getenv("JARVIS_RUNTIME_HEALTH_TOKEN", "")
    identity = os.getenv("JARVIS_RUNTIME_INSTANCE_ID", "")

    supplied = request.headers.getlist(
        "X-Jarvis-Health-Token"
    )

    if (
        len(supplied) != 1
        or not re.fullmatch(r"[a-f0-9]{64}", token)
        or not re.fullmatch(r"[a-f0-9]{64}", supplied[0])
        or not re.fullmatch(r"[a-f0-9]{32}", identity)
    ):
        return None

    if not secrets.compare_digest(token, supplied[0]):
        return None

    return identity


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if is_auth_disabled():
            return await call_next(request)

        path = request.url.path

        if path in PUBLIC_PATHS:
            return await call_next(request)

        if (
            path in RUNTIME_HEALTH_PATHS
            and "X-Jarvis-Health-Token" in request.headers
        ):
            identity = runtime_health_identity(request)

            if identity is None:
                return JSONResponse(
                    {"detail": "Invalid health credential"},
                    status_code=401,
                )

            response = await call_next(request)
            response.headers["X-Jarvis-Instance-ID"] = identity
            return response

        api_key = request.headers.get("X-API-Key")
        if api_key:
            store = get_api_key_store()
            client_ip = request.client.host if request.client else None
            if store.verify(api_key, client_ip=client_ip):
                return await call_next(request)
            return JSONResponse({"detail": "Invalid API key"}, status_code=401)

        if request.session.get(SESSION_KEY):
            return await call_next(request)

        if path.startswith("/api/"):
            return JSONResponse({"detail": "Not authenticated"}, status_code=401)

        return RedirectResponse(url="/login", status_code=307)
