from development_manager.core.tool import ToolRequest
from development_manager.tools.scheduler_tool import SchedulerTool, get_due_tasks
from jarvis.core.scheduler_service import SchedulerService


class FakeJarvis:
    def process_command(self, cmd):
        return f"OK:{cmd}"


async def test_scheduler_service_calls_callback(tmp_path):
    """#158: on_task_done вызывается с (task, response)."""
    db_path = tmp_path / "scheduler.sqlite3"

    tool = SchedulerTool(db_path=db_path)
    await tool.run(ToolRequest(
        name="scheduler",
        arguments={"action": "add", "delay_minutes": 0, "command": "статус"},
    ))

    calls = []

    async def on_done(task, response):
        calls.append((task, response))

    service = SchedulerService(
        jarvis_engine=FakeJarvis(),
        db_path=db_path,
        check_interval=1,
        on_task_done=on_done,
    )

    await service._check_and_run()

    assert len(calls) == 1
    task, response = calls[0]
    assert task["command"] == "статус"
    assert response == "OK:статус"


async def test_scheduler_service_works_without_callback(tmp_path):
    """Без on_task_done задача всё равно выполняется."""
    db_path = tmp_path / "scheduler.sqlite3"

    tool = SchedulerTool(db_path=db_path)
    await tool.run(ToolRequest(
        name="scheduler",
        arguments={"action": "add", "delay_minutes": 0, "command": "тест"},
    ))

    service = SchedulerService(
        jarvis_engine=FakeJarvis(),
        db_path=db_path,
        check_interval=1,
        on_task_done=None,
    )

    await service._check_and_run()

    assert get_due_tasks(db_path) == []