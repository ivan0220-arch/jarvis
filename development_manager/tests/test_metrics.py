from development_manager.knowledge.feedback_store import (
    FeedbackStore,
)
from development_manager.learning.metrics import (
    MetricsCalculator,
)


def test_success_rate(kb):
    kb.record_task(
        task_id="T-1", agent="A", description="d1", success=True
    )
    kb.record_task(
        task_id="T-2", agent="A", description="d2", success=False
    )
    kb.record_task(
        task_id="T-3", agent="B", description="d3", success=True
    )

    calc = MetricsCalculator(kb)

    assert calc.success_rate() == 2 / 3
    assert calc.success_rate(agent="A") == 0.5
    assert calc.success_rate(agent="B") == 1.0
    assert calc.success_rate(agent="C") == 0.0


def test_top_failing_tools(kb):
    kb.record_task(
        task_id="T-1",
        agent="A",
        description="d1",
        success=False,
        output={"tool": "python_syntax_check"},
        error="bad",
    )
    kb.record_task(
        task_id="T-2",
        agent="A",
        description="d2",
        success=False,
        output={"tool": "python_syntax_check"},
        error="bad",
    )
    kb.record_task(
        task_id="T-3",
        agent="A",
        description="d3",
        success=True,
        output={"tool": "project_scan"},
    )

    calc = MetricsCalculator(kb)
    failing = calc.top_failing_tools(limit=5)

    assert failing[0][0] == "python_syntax_check"
    assert failing[0][1] == 2


def test_best_tool_for(kb, tmp_path):
    fb = FeedbackStore(tmp_path / "fb.sqlite3")

    kb.record_task(
        task_id="T-1",
        agent="A",
        description="check syntax quickly",
        success=True,
        output={"tool": "python_syntax_check"},
    )
    kb.record_task(
        task_id="T-2",
        agent="A",
        description="syntax check again",
        success=False,
        output={"tool": "echo"},
    )

    fb.add(task_id="T-1", is_correct=True)
    fb.add(task_id="T-2", is_correct=False)

    calc = MetricsCalculator(kb, feedback_store=fb)

    assert calc.best_tool_for("syntax") == "python_syntax_check"
    assert calc.best_tool_for("unknown-keyword") is None