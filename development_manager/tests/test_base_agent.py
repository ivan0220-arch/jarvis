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