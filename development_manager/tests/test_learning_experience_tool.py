import pytest

from development_manager.core.tool import ToolRegistry, ToolRequest
from development_manager.agents.base_agent import AgentTask
from development_manager.agents.developer_agent import DeveloperAgent
from development_manager.tools.learning_experience_tool import LearningExperienceTool

from development_manager.tests.test_experience_retrieval import (
    env, store_env, admission_env,
    memory, save, negative, save_negative,
    search_manager, original,
)


def tools(memory):
    registry = ToolRegistry()

    registry.register(LearningExperienceTool(
        memory[1]._registry,
        search_manager(memory),
    ))

    return registry


async def search(memory, arguments=None):
    if arguments is None:
        arguments = {"error_id": original(memory).error_id}

    return await tools(memory).execute(ToolRequest(
        name="learning_experience_search",
        arguments=arguments,
    ))


async def test_positive_search(memory):
    save(memory)
    result = await search(memory)

    assert result.success
    assert result.output["positive_matches"] == 1
    assert result.output["exact_matches"] == 1
    assert result.output["automatic_apply_allowed"] is False


async def test_negative_search(negative):
    save_negative(negative)
    result = await search(negative)

    assert result.success
    assert result.output["negative_matches"] == 1


async def test_empty_history(memory):
    result = await search(memory)

    assert result.success
    assert result.output["matches"] == []


async def test_unknown_error(memory):
    result = await search(memory, {"error_id": "0" * 32})
    assert not result.success


@pytest.mark.parametrize("arguments", [
    {},
    {"error_id": "invalid"},
    {"error_id": None},
    {"error_id": "a" * 32, "command": "execute"},
])
async def test_invalid_arguments(memory, arguments):
    assert not (await search(memory, arguments)).success

async def test_developer_agent_learning(memory):
    save(memory)

    agent = DeveloperAgent(tools=tools(memory))

    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(AgentTask(
            task_id="LEARNING-001",
            description="Find previous experience",
            context={
                "tool": "learning_experience_search",
                "arguments": {
                    "error_id": original(memory).error_id,
                },
            },
        ))

        assert result.success
        assert result.output["tool"] == "learning_experience_search"

        output = result.output["output"]

        assert output["positive_matches"] == 1
        assert output["automatic_apply_allowed"] is False

    finally:
        await agent.stop()
