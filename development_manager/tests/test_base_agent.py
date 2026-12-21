import pytest

from development_manager.agents.base_agent import (
    AgentTask,
    BaseAgent,
)
from development_manager.core.exceptions import AgentError


class StubAgent(BaseAgent):
    __test__ = False

    async def on_initialize(self):
        pass

    async def on_start(self):
        pass

    async def on_stop(self):
        pass

    async def process_task(self, task):
        return {"echo": task.description}


async def test_base_agent_execute():
    agent = StubAgent(
        name="Stub",
        description="stub",
        instructions="do nothing",
    )

    await agent.initialize()
    await agent.start()

    try:
        task = AgentTask(task_id="T-001", description="hello")
        result = await agent.execute(task)

        assert result.success is True
        assert result.output == {"echo": "hello"}
        assert len(agent.task_history) == 1
    finally:
        await agent.stop()


async def test_empty_name_raises():
    with pytest.raises(AgentError):
        StubAgent(name="", description="d", instructions="i")

async def test_process_task_error_returns_failed_result():
    class FailingAgent(StubAgent):
        async def process_task(self, task):
            raise RuntimeError("processing failed")

    agent = FailingAgent(
        name="Failing",
        description="failing agent",
        instructions="test errors",
    )

    await agent.initialize()
    await agent.start()

    try:
        task = AgentTask(task_id="T-002", description="fail")
        result = await agent.execute(task)

        assert result.success is False
        assert result.error == "processing failed"
        assert result.agent_name == "Failing"
        assert result.task_id == "T-002"
        assert len(agent.task_history) == 1
        assert agent.task_history[0] == result
    finally:
        await agent.stop()

async def test_empty_task_description_raises():
    agent = StubAgent(
        name="Stub",
        description="stub",
        instructions="do nothing",
    )

    task = AgentTask(task_id="T-003", description="   ")

    with pytest.raises(AgentError, match="Task description cannot be empty"):
        await agent.execute(task)

    assert len(agent.task_history) == 0
def test_empty_instructions_raises():
    with pytest.raises(AgentError, match="Agent instructions cannot be empty"):
        StubAgent(
            name="Stub",
            description="stub",
            instructions="   ",
        )

async def test_result_timestamps_are_valid():
    agent = StubAgent(
        name="Stub",
        description="stub",
        instructions="do nothing",
    )

    await agent.initialize()
    await agent.start()

    try:
        task = AgentTask(task_id="T-004", description="timestamp test")
        result = await agent.execute(task)

        assert result.started_at is not None
        assert result.completed_at is not None
        assert result.started_at.tzinfo is not None
        assert result.completed_at.tzinfo is not None
        assert result.completed_at >= result.started_at
    finally:
        await agent.stop()

async def test_task_history_is_limited_to_1000_results():
    agent = StubAgent(
        name="Stub",
        description="stub",
        instructions="do nothing",
    )

    await agent.initialize()
    await agent.start()

    try:
        for i in range(1001):
            task = AgentTask(
                task_id=f"T-{i:04d}",
                description=f"task {i}",
            )
            await agent.execute(task)

        assert len(agent.task_history) == 1000
        assert agent.task_history[0].task_id == "T-0001"
        assert agent.task_history[-1].task_id == "T-1000"
    finally:
        await agent.stop()
async def test_concurrent_task_execution():
    import asyncio

    class ConcurrentAgent(StubAgent):
        async def process_task(self, task):
            await asyncio.sleep(0.05)
            return {"task_id": task.task_id}

    agent = ConcurrentAgent(
        name="Concurrent",
        description="concurrent agent",
        instructions="test concurrency",
    )

    await agent.initialize()
    await agent.start()

    try:
        tasks = [
            AgentTask(
                task_id=f"T-{i:03d}",
                description=f"task {i}",
            )
            for i in range(10)
        ]

        results = await asyncio.gather(
            *(agent.execute(task) for task in tasks)
        )

        assert len(results) == 10
        assert all(result.success for result in results)
        assert len(agent.task_history) == 10
        assert {
            result.task_id for result in agent.task_history
        } == {task.task_id for task in tasks}
    finally:
        await agent.stop()


@pytest.mark.parametrize("state", ["created", "ready", "stopped"])
async def test_agent_rejects_tasks_when_not_running(state):
    agent = StubAgent(
        name="Lifecycle",
        description="lifecycle test",
        instructions="test lifecycle",
    )

    if state in ("ready", "stopped"):
        await agent.initialize()

    if state == "stopped":
        await agent.start()
        await agent.stop()

    assert agent.state.value == state

    task = AgentTask(task_id="STATE-1", description="test")

    with pytest.raises(AgentError, match="Agent is not running"):
        await agent.execute(task)

    assert len(agent.task_history) == 0


async def test_agent_recovers_after_task_failure():
    class RecoveringAgent(StubAgent):
        async def process_task(self, task):
            if task.task_id == "FAIL":
                raise RuntimeError("Temporary failure")
            return {"recovered": True}

    agent = RecoveringAgent(
        name="Recovery",
        description="recovery test",
        instructions="test recovery",
    )

    await agent.initialize()
    await agent.start()

    try:
        failed = await agent.execute(
            AgentTask(task_id="FAIL", description="fail")
        )

        recovered = await agent.execute(
            AgentTask(task_id="OK", description="recover")
        )

        assert failed.success is False
        assert recovered.success is True
        assert agent.state.value == "running"
        assert len(agent.task_history) == 2

    finally:
        await agent.stop()


async def test_agent_tasks_actually_overlap():
    import asyncio

    entered = asyncio.Event()
    release = asyncio.Event()
    active = []

    class ParallelAgent(StubAgent):
        async def process_task(self, task):
            active.append(task.task_id)

            if len(active) == 2:
                entered.set()

            await release.wait()
            return task.task_id

    agent = ParallelAgent(
        name="Parallel",
        description="parallel test",
        instructions="test parallel execution",
    )

    await agent.initialize()
    await agent.start()

    tasks = [
        asyncio.create_task(agent.execute(
            AgentTask(task_id=str(i), description="parallel")
        ))
        for i in range(2)
    ]

    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert not any(task.done() for task in tasks)

    finally:
        release.set()
        await asyncio.gather(*tasks)
        await agent.stop()


async def test_agent_stop_waits_for_active_task():
    import asyncio

    entered = asyncio.Event()
    release = asyncio.Event()

    class BlockingAgent(StubAgent):
        async def process_task(self, task):
            entered.set()
            await release.wait()
            return {"completed": True}

    agent = BlockingAgent(
        name="GracefulStop",
        description="graceful stop test",
        instructions="test shutdown",
    )

    await agent.initialize()
    await agent.start()

    running = asyncio.create_task(agent.execute(
        AgentTask(task_id="ACTIVE", description="active task")
    ))

    await asyncio.wait_for(entered.wait(), timeout=2)

    stopping = asyncio.create_task(agent.stop())

    await asyncio.sleep(0)

    try:
        assert agent.state.value == "stopping"
        assert agent.active_task_count == 1
        assert not stopping.done()

        with pytest.raises(AgentError, match="Agent is not running"):
            await agent.execute(
                AgentTask(task_id="NEW", description="new task")
            )

    finally:
        release.set()
        result, _ = await asyncio.gather(running, stopping)

    assert result.success is True
    assert agent.active_task_count == 0
    assert agent.state.value == "stopped"


async def test_agent_cancelled_task_releases_active_count():
    import asyncio

    entered = asyncio.Event()

    class CancellableAgent(StubAgent):
        async def process_task(self, task):
            entered.set()
            await asyncio.Event().wait()

    agent = CancellableAgent(
        name="Cancellation",
        description="cancellation test",
        instructions="test cancellation",
    )

    await agent.initialize()
    await agent.start()

    running = asyncio.create_task(agent.execute(
        AgentTask(task_id="CANCEL", description="cancel task")
    ))

    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert agent.active_task_count == 1

    finally:
        running.cancel()

        with pytest.raises(asyncio.CancelledError):
            await running

        await agent.stop()

    assert agent.active_task_count == 0
    assert agent.state.value == "stopped"
