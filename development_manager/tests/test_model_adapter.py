from development_manager.agents.base_agent import AgentTask
from development_manager.agents.universal_agent import UniversalAgent
from development_manager.core.application import Application
from development_manager.core.tool import ToolRegistry
from development_manager.intelligence.model_adapter import (
    LocalEchoAdapter,
    ModelResponse,
)
from development_manager.tools.llm_tool import LLMTool


async def test_local_echo_adapter_returns_response():
    adapter = LocalEchoAdapter()

    response = await adapter.complete(
        prompt="Hello, world",
        system="You are a test assistant",
    )

    assert isinstance(response, ModelResponse)
    assert response.model == "local-echo-v1"
    assert "Hello, world" in response.text
    assert "You are a test assistant" in response.text
    assert response.tokens_in > 0
    assert response.tokens_out > 0


async def test_llm_tool_via_universal_agent():
    tools = ToolRegistry()
    tools.register(LLMTool(LocalEchoAdapter()))

    agent = UniversalAgent(
        name="LLM Agent",
        description="Test agent",
        instructions="You are a helpful assistant.",
        tools=tools,
        default_tool="llm",
    )

    app = Application()
    await agent.initialize()
    await agent.start()

    try:
        task = AgentTask(
            task_id="LLM-001",
            description="Say hello",
            context={
                "arguments": {"prompt": "Say hello to JARVIS"}
            },
        )

        result = await agent.execute(task)

        assert result.success is True
        assert result.output["tool"] == "llm"
        assert result.output["output"]["model"] == "local-echo-v1"
        assert "Say hello to JARVIS" in result.output["output"]["text"]
    finally:
        await agent.stop()