import asyncio
import hashlib
import json

from types import SimpleNamespace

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
from development_manager.intelligence.model_queue import ModelQueue
from development_manager.intelligence.model_context import (
    ModelContextManager, ContextRole,
)
from development_manager.intelligence.model_performance import ModelPerformanceMonitor
from development_manager.intelligence.model_manager import ModelManagerService
from development_manager.intelligence.resource_detection import ResourceSnapshot
from development_manager.knowledge.token_usage import TokenUsageTracker
from development_manager.tools.llm_tool import LLMTool

class MockCloudAdapter(ModelAdapter):
    model = "test-cloud"

    def __init__(self):
        self.calls = 0
        self.prompts = []
        self.text = "Analysis completed"
        self.error = None
        self.entered = asyncio.Event()
        self.wait = None
        self.on_complete = None

    def estimate_cost(self, prompt, system, pricing):
        return 0.001

    async def complete(self, prompt, system=""):
        self.calls += 1
        self.prompts.append(prompt)
        self.entered.set()

        if self.wait is not None:
            await self.wait.wait()

        if self.on_complete:
            self.on_complete()

        if self.error:
            raise self.error

        return ModelResponse(self.text, self.model, 100, 50)

def resources():
    return ResourceSnapshot(4, 16384, 8192, None)

async def approve(request):
    return True

@pytest.fixture
async def make_env(tmp_path):
    queues = []

    def create(
        *, cloud=False, approval=None, budget=1.0,
        supplier=resources, ready=True, context_options=None,
    ):
        catalog = ModelCatalog()
        registry = ModelRegistry(catalog)
        availability = ModelAvailabilityMonitor(catalog, registry)

        local = LocalEchoAdapter()
        local_spec = ModelSpec(
            provider="local",
            model=local.name,
            mode=Mode.LOCAL,
            capabilities=frozenset({Capability.CODE}),
            context_window=32768,
            ram_mb=128,
        )
        catalog.register(local_spec)
        availability.record_check(
            registry.bind(local_spec.model_id, local), True
        )

        routes = {local_spec.model_id: "default"}
        tracker = None
        adapter = None
        cloud_id = None

        if cloud:
            adapter = MockCloudAdapter()
            cloud_spec = ModelSpec(
                provider="cloud",
                model=adapter.model,
                mode=Mode.CLOUD,
                capabilities=frozenset({Capability.CODE}),
                context_window=32768,
            )
            catalog.register(cloud_spec)
            binding = registry.bind(cloud_spec.model_id, adapter)
            availability.record_check(binding, ready)

            cloud_id = cloud_spec.model_id
            routes[cloud_id] = "openai"

            tracker = TokenUsageTracker(tmp_path / "usage.sqlite3")

            tool = LLMTool(
                local, tracker, budget,
                openai_adapter=adapter,
                openai_pricing=(1.0, 2.0),
            )
        else:
            tool = LLMTool(local)

        tools = ToolRegistry()
        tools.register(tool)

        selector = ModelSelector(
            catalog, availability,
            cpu_only_models=frozenset({local_spec.model_id}),
        )
        router = ModelRouter(
            selector, registry, availability, tools, routes
        )

        queue = ModelQueue()
        queues.append(queue)

        contexts = ModelContextManager(**(context_options or {}))
        contexts.create("TASK-001", "Analyze project")

        performance = ModelPerformanceMonitor()

        service = ModelManagerService(
            selector=selector,
            router=router,
            queue=queue,
            contexts=contexts,
            performance=performance,
            resource_supplier=supplier,
            external_approval=approval,
        )

        return SimpleNamespace(
            service=service, queue=queue, contexts=contexts,
            performance=performance, tracker=tracker,
            adapter=adapter, local_id=local_spec.model_id,
            cloud_id=cloud_id, catalog=catalog,
            registry=registry, availability=availability,
        )

    yield create

    for queue in queues:
        await queue.close(cancel_running=True)

async def run(env, *modes, tokens=1):
    return await env.service.execute(
        "TASK-001",
        ModelSelectionRequest(
            Capability.CODE,
            context_tokens=tokens,
            allowed_modes=modes or (Mode.LOCAL,),
        ),
        agent="Developer Agent",
    )

async def test_local_end_to_end(make_env):
    env = make_env()

    result = await run(env)

    assert result.tool_result.success
    assert result.context_saved
    assert result.model_id == env.local_id
    assert env.contexts.get("TASK-001").revision == 1
    assert env.performance.stats(env.local_id).successes == 1

async def test_approved_cloud_multiple_requests(make_env):
    approvals = []

    async def gate(request):
        approvals.append(request)
        return True

    env = make_env(cloud=True, approval=gate)

    first = await run(env, Mode.CLOUD)
    second = await run(env, Mode.CLOUD)

    assert first.context_saved and second.context_saved
    assert env.adapter.calls == 2
    assert len(approvals) == 2
    assert approvals[0].digest != approvals[1].digest

    data = json.loads(env.adapter.prompts[1])

    assert data["history"][0]["content"] == "Analysis completed"
    assert env.tracker.total_cost(days=1) > 0
    assert env.performance.stats(env.cloud_id).successes == 2
    assert env.contexts.get("TASK-001").revision == 2

async def test_missing_approval(make_env):
    env = make_env(cloud=True)

    result = await run(env, Mode.CLOUD)

    assert not result.tool_result.success
    assert env.adapter.calls == 0

async def test_denied_approval(make_env):
    async def deny(request):
        return False

    env = make_env(cloud=True, approval=deny)

    result = await run(env, Mode.CLOUD)

    assert not result.tool_result.success
    assert env.adapter.calls == 0

async def test_approval_error(make_env):
    async def broken(request):
        raise RuntimeError("Approval failed")

    env = make_env(cloud=True, approval=broken)
    result = await run(env, Mode.CLOUD)

    assert not result.tool_result.success
    assert env.adapter.calls == 0

async def test_budget_protection(make_env):
    env = make_env(
        cloud=True, approval=approve, budget=0.0001
    )

    result = await run(env, Mode.CLOUD)

    assert not result.tool_result.success
    assert env.adapter.calls == 0
    assert env.tracker.total_cost(days=1) == 0

@pytest.mark.parametrize("replace_context", [False, True])
async def test_stale_context_rejected(make_env, replace_context):
    async def gate(request):
        if replace_context:
            env.contexts.remove("TASK-001")
            env.contexts.create("TASK-001", "New task")
        else:
            env.contexts.append(
                "TASK-001", ContextRole.USER, "Changed task"
            )
        return True

    env = make_env(cloud=True, approval=gate)

    result = await run(env, Mode.CLOUD)

    assert not result.tool_result.success
    assert env.adapter.calls == 0

async def test_duplicate_task_blocked(make_env):
    entered = asyncio.Event()
    release = asyncio.Event()

    async def gate(request):
        entered.set()
        await release.wait()
        return True

    env = make_env(cloud=True, approval=gate)

    first = asyncio.create_task(run(env, Mode.CLOUD))

    try:
        await asyncio.wait_for(entered.wait(), 2)
        second = await run(env, Mode.CLOUD)

        assert not second.tool_result.success
        assert env.adapter.calls == 0
    finally:
        release.set()

    assert (await first).tool_result.success
    assert env.adapter.calls == 1

async def test_no_automatic_cloud_fallback(make_env):
    snapshots = iter([
        resources(),
        ResourceSnapshot(4, 16384, 64, None),
    ])

    env = make_env(
        cloud=True,
        supplier=lambda: next(snapshots),
    )

    result = await run(env, Mode.LOCAL, Mode.CLOUD)

    assert not result.tool_result.success
    assert "selection changed" in result.tool_result.error
    assert env.adapter.calls == 0

async def test_closed_queue(make_env):
    env = make_env(cloud=True, approval=approve)

    await env.queue.close()

    result = await run(env, Mode.CLOUD)

    assert not result.tool_result.success
    assert env.adapter.calls == 0

async def test_success_preserved_on_context_limit(make_env):
    env = make_env(
        cloud=True, approval=approve,
        context_options={"max_message_chars": 64},
    )
    env.adapter.text = "x" * 100

    result = await run(env, Mode.CLOUD)

    assert result.tool_result.success
    assert not result.context_saved
    assert result.context_error
    assert env.adapter.calls == 1
    assert env.tracker.total_cost(days=1) > 0

async def test_success_preserved_when_context_changed(make_env):
    env = make_env(cloud=True, approval=approve)

    env.adapter.on_complete = lambda: env.contexts.append(
        "TASK-001", ContextRole.USER, "Updated task"
    )

    result = await run(env, Mode.CLOUD)

    assert result.tool_result.success
    assert not result.context_saved
    assert env.contexts.get("TASK-001").revision == 1

async def test_execution_cancelled(make_env):
    env = make_env(cloud=True, approval=approve)
    env.adapter.wait = asyncio.Event()

    task = asyncio.create_task(run(env, Mode.CLOUD))

    await asyncio.wait_for(env.adapter.entered.wait(), 2)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    async with asyncio.timeout(2):
        while env.queue.running_count:
            await asyncio.sleep(0)

    assert env.adapter.calls == 1
    assert env.performance.stats(env.cloud_id).cancelled == 1
    assert env.contexts.get("TASK-001").revision == 0

async def test_unavailable_model(make_env):
    env = make_env(cloud=True, approval=approve, ready=False)
    result = await run(env, Mode.CLOUD)

    assert not result.tool_result.success
    assert env.adapter.calls == 0

async def test_context_window_limit(make_env):
    env = make_env(cloud=True, approval=approve)

    result = await run(env, Mode.CLOUD, tokens=40000)

    assert not result.tool_result.success
    assert env.adapter.calls == 0

async def test_failure_does_not_retry(make_env):
    env = make_env(cloud=True, approval=approve)
    env.adapter.error = RuntimeError("Provider failure")

    result = await run(env, Mode.CLOUD)

    assert not result.tool_result.success
    assert env.adapter.calls == 1
    assert env.performance.stats(env.cloud_id).failures == 1
    assert env.contexts.get("TASK-001").revision == 0

async def test_remote_runtime_unavailable(make_env):
    env = make_env(cloud=True)

    spec = ModelSpec(
        provider="remote",
        model=env.adapter.model,
        mode=Mode.REMOTE,
        capabilities=frozenset({Capability.CODE}),
        context_window=32768,
    )
    env.catalog.register(spec)
    binding = env.registry.bind(spec.model_id, env.adapter)
    env.availability.record_check(binding, True)

    result = await run(env, Mode.REMOTE)

    assert not result.tool_result.success
    assert env.adapter.calls == 0
