import asyncio

import pytest

from development_manager.core.tool import ToolRegistry
from development_manager.intelligence.model_adapter import (
    ModelAdapter, ModelResponse, LocalEchoAdapter,
)
from development_manager.intelligence.model_catalog import (
    ModelCatalog, ModelSpec,
    ModelCapability as Capability,
    ModelExecutionMode as Mode,
)
from development_manager.intelligence.model_registry import ModelRegistry
from development_manager.intelligence.model_availability import ModelAvailabilityMonitor
from development_manager.intelligence.model_selection import (
    ModelSelector, ModelSelectionRequest,
)
from development_manager.intelligence.model_router import ModelRouter
from development_manager.intelligence.resource_detection import ResourceSnapshot
from development_manager.knowledge.token_usage import TokenUsageTracker
from development_manager.tools.llm_tool import LLMTool


class CloudAdapter(ModelAdapter):
    model = "test-cloud"

    def __init__(self):
        self.calls = 0
        self.error = None

    def estimate_cost(self, prompt, system, pricing):
        return 0.001

    async def complete(self, prompt, system=""):
        self.calls += 1
        if self.error:
            raise self.error
        return ModelResponse("result", self.model, 100, 50)


def make_router(
    tmp_path, *, mode=Mode.CLOUD, budget=1.0,
    pricing=(1.0, 2.0), ready=True, mismatch=False,
    route=True,
):
    catalog = ModelCatalog()
    registry = ModelRegistry(catalog)
    monitor = ModelAvailabilityMonitor(catalog, registry)
    tracker = None

    if mode == Mode.LOCAL:
        adapter = LocalEchoAdapter()
        model = adapter.name
        provider = "default"
        tool = LLMTool(adapter)
    else:
        adapter = CloudAdapter()
        model = adapter.model
        provider = "openai"
        tracker = TokenUsageTracker(tmp_path / "usage.sqlite3")

        tool = LLMTool(
            LocalEchoAdapter(),
            tracker,
            budget,
            openai_adapter=CloudAdapter() if mismatch else adapter,
            openai_pricing=pricing,
        )

    spec = ModelSpec(
        provider="test",
        model=model,
        mode=mode,
        capabilities=frozenset({Capability.CODE}),
        context_window=32768,
        ram_mb=128,
    )

    catalog.register(spec)
    binding = registry.bind(spec.model_id, adapter)

    if ready:
        monitor.record_check(binding, True)

    selector = ModelSelector(
        catalog, monitor,
        cpu_only_models=frozenset({spec.model_id}),
    )

    tools = ToolRegistry()
    tools.register(tool)

    router = ModelRouter(
        selector, registry, monitor, tools,
        {spec.model_id: provider} if route else {},
    )

    return router, adapter, tracker


async def execute(router, mode=Mode.CLOUD, **kwargs):
    return await router.execute(
        ModelSelectionRequest(
            Capability.CODE, allowed_modes=(mode,),
        ),
        ResourceSnapshot(4, 16384, 8192, None),
        prompt="Analyze code",
        agent="Developer Agent",
        task_id="TEST-001",
        **kwargs,
    )


async def test_local_execution(tmp_path):
    router, _, _ = make_router(tmp_path, mode=Mode.LOCAL)
    result = await execute(router, Mode.LOCAL)

    assert result.success
    assert result.output["model"] == "local-echo-v1"


async def test_cloud_execution_and_accounting(tmp_path):
    router, adapter, tracker = make_router(tmp_path)
    result = await execute(router)

    assert result.success
    assert result.output["model"] == "test-cloud"
    assert adapter.calls == 1
    assert tracker.total_cost(days=1) > 0
    assert tracker.total_tokens(days=1) == {
        "tokens_in": 100,
        "tokens_out": 50,
    }


async def test_budget_rejects_request(tmp_path):
    router, adapter, _ = make_router(tmp_path, budget=0.0001)
    result = await execute(router)

    assert not result.success
    assert adapter.calls == 0


async def test_missing_pricing(tmp_path):
    router, adapter, _ = make_router(tmp_path, pricing=None)
    result = await execute(router)

    assert not result.success
    assert adapter.calls == 0


async def test_adapter_mismatch(tmp_path):
    router, adapter, _ = make_router(tmp_path, mismatch=True)
    result = await execute(router)

    assert not result.success
    assert adapter.calls == 0


async def test_model_not_ready(tmp_path):
    router, adapter, _ = make_router(tmp_path, ready=False)
    result = await execute(router)

    assert not result.success
    assert adapter.calls == 0


async def test_missing_route(tmp_path):
    router, adapter, _ = make_router(tmp_path, route=False)
    result = await execute(router)

    assert not result.success
    assert adapter.calls == 0


async def test_remote_execution_blocked(tmp_path):
    router, adapter, _ = make_router(tmp_path, mode=Mode.REMOTE)
    result = await execute(router, Mode.REMOTE)

    assert not result.success
    assert adapter.calls == 0


async def test_no_retry_after_failure(tmp_path):
    router, adapter, _ = make_router(tmp_path)
    adapter.error = RuntimeError("Provider unavailable")

    result = await execute(router)

    assert not result.success
    assert adapter.calls == 1


async def test_cancellation(tmp_path):
    router, adapter, _ = make_router(tmp_path)
    adapter.error = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await execute(router)

    assert adapter.calls == 1


async def test_invalid_timeout(tmp_path):
    router, adapter, _ = make_router(tmp_path)
    result = await execute(router, timeout=0)

    assert not result.success
    assert adapter.calls == 0
