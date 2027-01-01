import asyncio
import hashlib
import re

import httpx
import pytest

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)
from development_manager.execution.runtime_health import (
    RuntimeHealthProbe,
    RuntimeHealthState as State,
)


IDENTITY = "a" * 32
TOKEN = "b" * 64


async def test_generated_token_rotation(tmp_path):
    program = """
import hashlib
import os
from pathlib import Path

token = os.environ["JARVIS_RUNTIME_HEALTH_TOKEN"]

Path("token_hash.txt").write_text(
    hashlib.sha256(token.encode()).hexdigest()
)
"""

    backend = PythonProcessBackend(
        ("-c", program),
        tmp_path,
        health_auth=True,
    )

    tokens = []

    for _ in range(2):
        child = await backend.start()

        result = await asyncio.wait_for(child.wait(), 10)

        assert result.exit_code == 0
        assert re.fullmatch(r"[a-f0-9]{64}", child.health_token)

        digest = hashlib.sha256(
            child.health_token.encode()
        ).hexdigest()

        assert digest == (tmp_path / "token_hash.txt").read_text()

        tokens.append(child.health_token)

    assert tokens[0] != tokens[1]


async def test_token_not_inherited(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "JARVIS_RUNTIME_HEALTH_TOKEN", TOKEN
    )

    backend = PythonProcessBackend(
        (
            "-c",
            "import os; assert 'JARVIS_RUNTIME_HEALTH_TOKEN' not in os.environ",
        ),
        tmp_path,
    )

    child = await backend.start()

    result = await asyncio.wait_for(child.wait(), 10)

    assert result.exit_code == 0
    assert child.health_token is None


async def test_authenticated_probe(monkeypatch):
    expected = {"token": TOKEN, "identity": IDENTITY}
    calls = []

    def handler(request):
        calls.append(request.url.path)

        if request.headers.get(
            "X-Jarvis-Health-Token"
        ) != expected["token"]:
            return httpx.Response(401)

        return httpx.Response(
            200,
            json={
                "status": (
                    "alive"
                    if request.url.path.endswith("/live")
                    else "ready"
                )
            },
            headers={
                "X-Jarvis-Instance-ID": expected["identity"]
            },
        )

    original = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)

    probe = RuntimeHealthProbe(
        8001,
        require_instance_identity=True,
        require_health_auth=True,
    )

    probe.bind_instance(IDENTITY, health_token=TOKEN)

    assert (await probe.check()).ready

    expected["token"] = "c" * 64
    expected["identity"] = "d" * 32

    assert (await probe.check()).state == State.INVALID

    probe.bind_instance(
        expected["identity"],
        health_token=expected["token"],
    )

    assert (await probe.check()).ready
    assert len(calls) == 5


async def test_unbound_authentication():
    probe = RuntimeHealthProbe(
        8001,
        require_instance_identity=True,
        require_health_auth=True,
    )

    assert (await probe.check()).state == State.INVALID


@pytest.mark.parametrize("token", [None, "bad", "g" * 64])
def test_invalid_health_token(token):
    probe = RuntimeHealthProbe(
        8001,
        require_instance_identity=True,
        require_health_auth=True,
    )

    with pytest.raises(ValueError):
        probe.bind_instance(IDENTITY, health_token=token)


def test_auth_requires_identity():
    with pytest.raises(ValueError):
        RuntimeHealthProbe(
            8001, require_health_auth=True
        )
