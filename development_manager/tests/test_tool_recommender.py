from development_manager.agents.base_agent import AgentTask
from development_manager.agents.universal_agent import UniversalAgent
from development_manager.core.tool import ToolRegistry
from development_manager.knowledge.feedback_store import (
    FeedbackStore,
)
from development_manager.learning.metrics import (
    MetricsCalculator,
)
from development_manager.learning.recommender import (
    ToolRecommender,
)


def test_recommender_empty_history(kb, tmp_path):
    fb = FeedbackStore(tmp_path / "fb.sqlite3")
    metrics = MetricsCalculator(kb, feedback_store=fb)
    rec = ToolRecommender(metrics)

    assert rec.recommend("check syntax of core module") is None
    assert rec.recommend("") is None
    assert rec.recommend("   ") is None


def test_recommender_finds_tool(kb, tmp_path):
    fb = FeedbackStore(tmp_path / "fb.sqlite3")

    kb.record_task(
        task_id="T-1",
        agent="A",
        description="check syntax of core module",
        success=True,
        output={"tool": "python_syntax_check"},
    )
    fb.add(task_id="T-1", is_correct=True)

    metrics = MetricsCalculator(kb, feedback_store=fb)
    rec = ToolRecommender(metrics)

    tool = rec.recommend("please check syntax again")
    assert tool == "python_syntax_check"


def test_recommender_prefers_better_tool(kb, tmp_path):
    fb = FeedbackStore(tmp_path / "fb.sqlite3")

    # echo: 0/2 correct, project_scan: 2/2 correct
    kb.record_task(
        task_id="T-1",
        agent="A",
        description="scan project root",
        success=False,
        output={"tool": "echo"},
    )
    kb.record_task(
        task_id="T-2",
        agent="A",
        description="scan project root",
        success=True,
        output={"tool": "project_scan"},
    )
    fb.add(task_id="T-1", is_correct=False)
    fb.add(task_id="T-2", is_correct=True)

    metrics = MetricsCalculator(kb, feedback_store=fb)
    rec = ToolRecommender(metrics)

    assert rec.recommend("scan project again") == "project_scan"


async def test_universal_agent_uses_recommender(kb, tmp_path):
    fb = FeedbackStore(tmp_path / "fb.sqlite3")

    kb.record_task(
        task_id="T-1",
        agent="A",
        description="check syntax of core module",
        success=True,
        output={"tool": "python_syntax_check"},
    )
    fb.add(task_id="T-1", is_correct=True)

    metrics = MetricsCalculator(kb, feedback_store=fb)
    rec = ToolRecommender(metrics)

    tools = ToolRegistry()
    from development_manager.tools import register_all_tools
    register_all_tools(tools)

    agent = UniversalAgent(
        name="Test Agent",
        description="Test",
        instructions="Test",
        tools=tools,
        default_tool=None,
        recommender=rec,
    )

    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(AgentTask(
            task_id="T-2",
            description="check syntax again",
            context={
                "arguments": {
                    "path": "development_manager/core/tool.py",
                }
            },
        ))

        assert result.success is True
        assert result.output["tool"] == "python_syntax_check"
        assert result.output["recommended"] is True
        assert result.output["output"]["valid"] is True
    finally:
        await agent.stop()


async def test_universal_agent_without_recommender(kb, tools):
    # Если recommender нет и default_tool=None — no_tool_selected
    agent = UniversalAgent(
        name="NoReco Agent",
        description="Test",
        instructions="Test",
        tools=tools,
        default_tool=None,
        recommender=None,
    )

    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(AgentTask(
            task_id="T-3",
            description="do something",
            context={},
        ))

        assert result.success is False
        assert result.error == "No tool selected"
        assert result.output["success"] is False
        assert result.output["status"] == "no_tool_selected"
    finally:
        await agent.stop()