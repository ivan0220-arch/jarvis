import httpx
import pytest

from development_manager.execution.runtime_health import (
    RuntimeHealthProbe,
    RuntimeHealthState as State,
)


CURRENT = "a" * 32
OLD = "b" * 32

LIVE = "/api/health/live"
READY = "/api/health/ready"


@pytest.fixture
def fake_server(monkeypatch):
    headers = {
        LIVE: CURRENT,
        READY: CURRENT,
    }

    calls = []

    def handler(request):
        path = request.url.path
        calls.append(path)

        identity = headers[path]
        response_headers = {}

        if identity is not None:
            response_headers["X-Jarvis-Instance-ID"] = identity

        return httpx.Response(
            200,
            json={
                "status": "alive" if path == LIVE else "ready"
            },
            headers=response_headers,
        )

    original = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)

    return headers, calls


@pytest.mark.parametrize(
    "live_id,ready_id,expected,live",
    [
        (CURRENT, CURRENT, State.READY, True),
        (OLD, CURRENT, State.INVALID, False),
        (None, CURRENT, State.INVALID, False),
        (CURRENT, OLD, State.INVALID, True),
        (CURRENT, None, State.INVALID, True),
        (CURRENT, CURRENT + ", " + CURRENT, State.INVALID, True),
    ],
)
async def test_identity_validation(
    fake_server, live_id, ready_id, expected, live
):
    headers, calls = fake_server

    headers[LIVE] = live_id
    headers[READY] = ready_id

    probe = RuntimeHealthProbe(
        8001, require_instance_identity=True
    )

    probe.bind_instance(CURRENT)

    result = await probe.check()

    assert result.state == expected
    assert result.ready is (expected == State.READY)
    assert result.live is live

    assert calls == ([LIVE, READY] if live else [LIVE])


async def test_unbound_instance(fake_server):
    _, calls = fake_server

    probe = RuntimeHealthProbe(
        8001, require_instance_identity=True
    )

    result = await probe.check()

    assert result.state == State.INVALID
    assert not result.ready
    assert calls == []


async def test_previous_instance_rejected(fake_server):
    headers, _ = fake_server

    probe = RuntimeHealthProbe(
        8001, require_instance_identity=True
    )

    probe.bind_instance(CURRENT)
    assert (await probe.check()).ready

    probe.bind_instance(OLD)

    assert (await probe.check()).state == State.INVALID

    headers[LIVE] = OLD
    headers[READY] = OLD

    assert (await probe.check()).ready


async def test_legacy_server_compatibility(fake_server):
    headers, _ = fake_server

    headers[LIVE] = None
    headers[READY] = None

    probe = RuntimeHealthProbe(8001)

    assert (await probe.check()).ready


@pytest.mark.parametrize(
    "identity",
    [None, "", "g" * 32, "A" * 32, "a" * 31],
)
def test_invalid_identity(identity):
    probe = RuntimeHealthProbe(
        8001, require_instance_identity=True
    )

    with pytest.raises(ValueError):
        probe.bind_instance(identity)
