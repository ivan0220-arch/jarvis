import asyncio

import httpx
import pytest

from jarvis.gateway.api import server


@pytest.fixture
async def load_client(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")

    async with server.app.router.lifespan_context(server.app):
        transport = httpx.ASGITransport(app=server.app)

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            yield client

    assert not server.wf_app.running
    assert not server.websocket_manager.clients
    assert not server.websocket_manager.subscriptions


async def test_100_sequential_requests(load_client):
    routes = [
        "/api/health/live",
        "/api/health/ready",
        "/api/tools",
        "/api/agents/status",
    ]

    for index in range(100):
        endpoint = routes[index % len(routes)]
        response = await load_client.get(endpoint)

        assert response.status_code == 200, response.text


async def test_20_concurrent_requests(load_client):
    routes = [
        "/api/health/live",
        "/api/health/ready",
        "/api/tools",
        "/api/agents/status",
    ]

    responses = await asyncio.wait_for(
        asyncio.gather(
            *(
                load_client.get(routes[index % len(routes)])
                for index in range(20)
            )
        ),
        timeout=15,
    )

    assert len(responses) == 20
    assert all(r.status_code == 200 for r in responses)


async def test_concurrent_tool_results_are_isolated(
    load_client,
    monkeypatch,
):
    original_execute = server.tools.execute
    active = 0
    peak = 0

    async def delayed_execute(request):
        nonlocal active, peak

        active += 1
        peak = max(peak, active)

        try:
            await asyncio.sleep(0.02)
            return await original_execute(request)
        finally:
            active -= 1

    monkeypatch.setattr(
        server.tools,
        "execute",
        delayed_execute,
    )

    markers = [
        f"load-marker-{index:03d}"
        for index in range(20)
    ]

    responses = await asyncio.wait_for(
        asyncio.gather(
            *(
                load_client.post(
                    "/api/tools/echo",
                    json={"arguments": {"marker": marker}},
                )
                for marker in markers
            )
        ),
        timeout=15,
    )

    for marker, response in zip(markers, responses):
        assert response.status_code == 200, response.text
        assert response.json()["success"] is True
        assert marker in response.text

        assert all(
            other not in response.text
            for other in markers
            if other != marker
        )

    assert peak > 1
    assert active == 0


async def test_invalid_requests_do_not_break_healthy_requests(
    load_client,
):
    requests = []

    for _ in range(10):
        requests.append(
            load_client.get("/api/usage/stats?days=0")
        )
        requests.append(
            load_client.get("/api/health/live")
        )

    responses = await asyncio.wait_for(
        asyncio.gather(*requests),
        timeout=15,
    )

    assert sum(r.status_code == 422 for r in responses) == 10
    assert sum(r.status_code == 200 for r in responses) == 10

    response = await load_client.get("/api/health/ready")
    assert response.status_code == 200


async def test_parallel_timeout_isolation(
    load_client,
    monkeypatch,
):
    original_execute = server.tools.execute
    cancelled = asyncio.Event()

    monkeypatch.setattr(
        server,
        "TOOL_TIMEOUT_SECONDS",
        0.5,
    )

    async def execute(request):
        if request.arguments.get("marker") == "blocked":
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        return await original_execute(request)

    monkeypatch.setattr(server.tools, "execute", execute)

    blocked, healthy = await asyncio.wait_for(
        asyncio.gather(
            load_client.post(
                "/api/tools/echo",
                json={"arguments": {"marker": "blocked"}},
            ),
            load_client.post(
                "/api/tools/echo",
                json={"arguments": {"marker": "healthy"}},
            ),
        ),
        timeout=10,
    )

    assert blocked.status_code == 504
    assert healthy.status_code == 200
    assert cancelled.is_set()

    response = await load_client.get("/api/health/ready")
    assert response.status_code == 200
