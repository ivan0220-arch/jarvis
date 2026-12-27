import asyncio

import httpx
import pytest

from development_manager.intelligence.remote_compute import (
    RemoteComputeClient,
    RemoteComputeError,
    RemoteNodeConfig,
    parse_node_health,
)


def station_payload():
    return {
        "node_id": "station-01",
        "ready": True,
        "resources": {
            "logical_cpus": 16,
            "ram_total_mb": 131072,
            "ram_available_mb": 110000,
            "gpus": [
                {
                    "index": 0,
                    "name": "RTX 2080 Ti",
                    "total_vram_mb": 22528,
                    "free_vram_mb": 21000,
                },
                {
                    "index": 1,
                    "name": "RTX 2080 Ti",
                    "total_vram_mb": 22528,
                    "free_vram_mb": 18000,
                },
            ],
        },
        "model_ids": ["local/code-model"],
    }


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setenv("JARVIS_COMPUTE_TOKEN", "test-token")
    return RemoteNodeConfig(
        "station-01", "https://station.test:8443"
    )


def test_station_resources():
    health = parse_node_health(station_payload(), "station-01")

    assert health.ready
    assert health.resources.logical_cpus == 16
    assert health.resources.ram_total_mb == 131072
    assert len(health.resources.gpus) == 2
    assert health.resources.max_free_vram_mb == 21000


def test_station_not_ready():
    health = parse_node_health({
        "node_id": "station-01",
        "ready": False,
        "resources": None,
        "model_ids": [],
    }, "station-01")

    assert not health.ready
    assert health.resources is None


@pytest.mark.parametrize("url", [
    "http://station.test",
    "ftp://station.test",
    "https://user:pass@station.test",
    "https://station.test/other",
    "https://station.test?secret=123",
    "https://station.test#fragment",
    "https://station.test:99999",
    "https://",
    "https://station test",
    "https://station.test\\other",
])
def test_invalid_node_url(url):
    with pytest.raises(ValueError):
        RemoteNodeConfig("station-01", url)


def test_valid_node_url():
    config = RemoteNodeConfig(
        "station-01", "https://station.test:8443/"
    )
    assert config.base_url == "https://station.test:8443"


@pytest.mark.parametrize("changes", [
    {"node_id": "other-station"},
    {"ready": "yes"},
    {"model_ids": ["model", "model"]},
    {"model_ids": "model"},
    {"resources": None},
    {"resources": {}},
    {"resources": {"logical_cpus": True}},
    {"model_ids": [123]},
])
def test_invalid_health_response(changes):
    payload = station_payload()
    payload.update(changes)

    with pytest.raises(RemoteComputeError):
        parse_node_health(payload, "station-01")


def test_invalid_gpu_memory():
    payload = station_payload()
    payload["resources"]["gpus"][0]["free_vram_mb"] = 99999

    with pytest.raises(RemoteComputeError):
        parse_node_health(payload, "station-01")


def test_duplicate_gpu_indexes():
    payload = station_payload()
    payload["resources"]["gpus"][1]["index"] = 0

    with pytest.raises(RemoteComputeError):
        parse_node_health(payload, "station-01")


async def test_remote_connection(config):
    async def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/api/compute/health"
        assert request.headers["Authorization"] == "Bearer test-token"

        return httpx.Response(200, json=station_payload())

    client = RemoteComputeClient(
        config, transport=httpx.MockTransport(handler)
    )

    result = await client.check_health()

    assert result.ready
    assert result.node_id == "station-01"


@pytest.mark.parametrize("token", ["", "invalid token"])
async def test_invalid_token(config, monkeypatch, token):
    monkeypatch.setenv("JARVIS_COMPUTE_TOKEN", token)

    async def handler(request):
        pytest.fail("Unexpected network request")

    client = RemoteComputeClient(
        config, transport=httpx.MockTransport(handler)
    )

    with pytest.raises(RemoteComputeError):
        await client.check_health()


@pytest.mark.parametrize("status", [401, 503, 302])
async def test_http_failure(config, status):
    calls = []

    async def handler(request):
        calls.append(request)
        return httpx.Response(
            status,
            headers={"Location": "https://other.test/"},
        )

    client = RemoteComputeClient(
        config, transport=httpx.MockTransport(handler)
    )

    with pytest.raises(RemoteComputeError):
        await client.check_health()

    assert len(calls) == 1


async def test_invalid_json(config):
    client = RemoteComputeClient(
        config,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, text="invalid-json")
        ),
    )

    with pytest.raises(RemoteComputeError):
        await client.check_health()


async def test_oversized_response(config):
    client = RemoteComputeClient(
        config,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, content=b"x" * 100000
            )
        ),
    )

    with pytest.raises(RemoteComputeError, match="too large"):
        await client.check_health()


async def test_unexpected_encoding(config):
    client = RemoteComputeClient(
        config,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"Content-Encoding": "gzip"},
                stream=httpx.ByteStream(b"invalid"),
            )
        ),
    )

    with pytest.raises(RemoteComputeError):
        await client.check_health()


async def test_connection_error(config):
    async def handler(request):
        raise httpx.ConnectError("Connection unavailable")

    client = RemoteComputeClient(
        config, transport=httpx.MockTransport(handler)
    )

    with pytest.raises(RemoteComputeError):
        await client.check_health()


async def test_connection_timeout(config):
    async def handler(request):
        await asyncio.sleep(10)

    client = RemoteComputeClient(
        config,
        timeout=0.05,
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(RemoteComputeError):
        await client.check_health()


async def test_connection_cancelled(config):
    entered = asyncio.Event()

    async def handler(request):
        entered.set()
        await asyncio.Event().wait()

    client = RemoteComputeClient(
        config, transport=httpx.MockTransport(handler)
    )

    task = asyncio.create_task(client.check_health())

    await asyncio.wait_for(entered.wait(), 2)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
