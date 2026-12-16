from development_manager.core.tool import ToolRequest
from development_manager.tools.scheduler_tool import SchedulerTool


async def test_scheduler_add_and_list(tmp_path):
    tool = SchedulerTool(db_path=tmp_path / "scheduler.sqlite3")

    add_result = await tool.run(
        ToolRequest(
            name="scheduler",
            arguments={
                "action": "add",
                "delay_minutes": 10,
                "command": "статус",
            },
        )
    )
    assert add_result.success is True
    assert add_result.output["task_id"] == 1
    assert add_result.output["command"] == "статус"

    list_result = await tool.run(
        ToolRequest(name="scheduler", arguments={"action": "list"})
    )
    assert list_result.success is True
    assert list_result.output["count"] == 1


async def test_scheduler_cancel(tmp_path):
    tool = SchedulerTool(db_path=tmp_path / "scheduler.sqlite3")

    add = await tool.run(
        ToolRequest(
            name="scheduler",
            arguments={"action": "add", "delay_minutes": 5, "command": "тест"},
        )
    )
    task_id = add.output["task_id"]

    cancel = await tool.run(
        ToolRequest(
            name="scheduler",
            arguments={"action": "cancel", "task_id": task_id},
        )
    )
    assert cancel.success is True
    assert cancel.output["status"] == "cancelled"

    list_result = await tool.run(
        ToolRequest(name="scheduler", arguments={"action": "list"})
    )
    assert list_result.output["count"] == 0


async def test_scheduler_missing_args(tmp_path):
    tool = SchedulerTool(db_path=tmp_path / "scheduler.sqlite3")

    result = await tool.run(
        ToolRequest(name="scheduler", arguments={"action": "add"})
    )
    assert result.success is False
    assert "required" in result.error