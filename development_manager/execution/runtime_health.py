from __future__ import annotations

import asyncio
import json
import math
import re

from dataclasses import dataclass
from enum import StrEnum

import httpx


class RuntimeHealthState(StrEnum):
    READY = "ready"
    NOT_READY = "not_ready"
    UNREACHABLE = "unreachable"
    INVALID = "invalid"
    TIMEOUT = "timeout"


@dataclass(frozen=True, slots=True)
class RuntimeHealthReport:
    state: RuntimeHealthState
    live: bool
    ready: bool


class RuntimeHealthProbe:
    MAX_RESPONSE_BYTES = 4096

    def __init__(
        self, port, *, timeout=5.0,
        require_instance_identity=False,
        require_health_auth=False,
    ):
        if type(require_instance_identity) is not bool:
            raise ValueError("Invalid identity policy")

        if type(require_health_auth) is not bool:
            raise ValueError("Invalid health auth policy")

        if require_health_auth and not require_instance_identity:
            raise ValueError("Health authentication requires identity")

        self._require_health_auth = require_health_auth
        self._health_token = None

        self._require_identity = require_instance_identity
        self._instance_id = None

        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid port")

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or not 0.01 <= timeout <= 30
        ):
            raise ValueError("Invalid health timeout")

        self._url = f"http://127.0.0.1:{port}"
        self._timeout = float(timeout)

    def bind_instance(self, instance_id, *, health_token=None):
        if not isinstance(instance_id, str) or not re.fullmatch(
            r"[a-f0-9]{32}", instance_id
        ):
            raise ValueError("Invalid runtime identity")

        if health_token is not None and (
            not isinstance(health_token, str)
            or not re.fullmatch(r"[a-f0-9]{64}", health_token)
        ):
            raise ValueError("Invalid health credential")

        if self._require_health_auth and health_token is None:
            raise ValueError("Health credential required")

        self._instance_id = instance_id
        self._health_token = health_token

    async def _read(self, client, path, *, instance_id=None):
        async with client.stream("GET", path) as response:
            if (
                instance_id is not None
                and response.headers.get("X-Jarvis-Instance-ID")
                != instance_id
            ):
                raise ValueError("Runtime identity mismatch")

            if response.headers.get(
                "content-encoding", "identity"
            ).lower() != "identity":
                raise ValueError("Unexpected content encoding")

            data = bytearray()

            async for chunk in response.aiter_bytes(
                chunk_size=1024
            ):
                data.extend(chunk)

                if len(data) > self.MAX_RESPONSE_BYTES:
                    raise ValueError("Health response too large")

            return response.status_code, json.loads(data)

    async def check(self):
        live = False

        def report(state, ready=False):
            return RuntimeHealthReport(
                state=state,
                live=live,
                ready=ready,
            )

        expected = (
            self._instance_id if self._require_identity else None
        )

        if self._require_identity and expected is None:
            return report(RuntimeHealthState.INVALID)

        headers = {"Accept-Encoding": "identity"}

        if self._require_health_auth:
            if self._health_token is None:
                return report(RuntimeHealthState.INVALID)

            headers["X-Jarvis-Health-Token"] = self._health_token

        try:
            async with asyncio.timeout(self._timeout):
                async with httpx.AsyncClient(
                    base_url=self._url,
                    timeout=self._timeout,
                    trust_env=False,
                    follow_redirects=False,
                    headers=headers,
                ) as client:
                    code, data = await self._read(
                        client,
                        "/api/health/live",
                        instance_id=expected,
                    )

                    if code != 200 or data != {"status": "alive"}:
                        return report(RuntimeHealthState.INVALID)

                    live = True

                    code, data = await self._read(
                        client,
                        "/api/health/ready",
                        instance_id=expected,
                    )

                    if code == 200 and data == {"status": "ready"}:
                        return report(
                            RuntimeHealthState.READY,
                            ready=True,
                        )

                    if code == 503 and data == {"status": "not_ready"}:
                        return report(RuntimeHealthState.NOT_READY)

                    return report(RuntimeHealthState.INVALID)

        except (TimeoutError, httpx.TimeoutException):
            return report(RuntimeHealthState.TIMEOUT)

        except httpx.TransportError:
            return report(RuntimeHealthState.UNREACHABLE)

        except (ValueError, UnicodeError):
            return report(RuntimeHealthState.INVALID)
