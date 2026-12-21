from development_manager.core.tool import ToolRequest
from development_manager.tools.scheduler_tool import SchedulerTool, get_due_tasks
from jarvis.core.scheduler_service import SchedulerService
from jarvis.core.engine import CommandOutcome


class FakeJarvis:
    async def async_process_command_result(self, cmd):
        return CommandOutcome(response=f"OK:{cmd}")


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


async def test_scheduler_executes_async_tool(tmp_path, monkeypatch):
    from jarvis.core.engine import JarvisEngine

    monkeypatch.chdir(tmp_path)

    db_path = tmp_path / "scheduler.sqlite3"
    engine = JarvisEngine()
    tool = SchedulerTool(db_path=db_path)

    added = await tool.run(ToolRequest(
        name="scheduler",
        arguments={
            "action": "add",
            "delay_minutes": 0,
            "command": "инструмент echo hello=world",
        },
    ))

    assert added.success is True

    calls = []

    async def on_done(task, response):
        calls.append((task, response))

    service = SchedulerService(
        jarvis_engine=engine,
        db_path=db_path,
        on_task_done=on_done,
    )

    await service._check_and_run()

    assert len(calls) == 1

    task, response = calls[0]

    assert "echo" in response
    assert "world" in response
    assert "Ошибка" not in response
    assert get_due_tasks(db_path) == []


async def test_scheduler_async_exception_marks_task_failed(tmp_path):
    db_path = tmp_path / "scheduler.sqlite3"
    tool = SchedulerTool(db_path=db_path)

    added = await tool.run(ToolRequest(
        name="scheduler",
        arguments={
            "action": "add",
            "delay_minutes": 0,
            "command": "тест",
        },
    ))

    assert added.success is True

    attempts = []
    notifications = []

    class FailingJarvis:
        async def async_process_command_result(self, command):
            attempts.append(command)
            raise RuntimeError("Scheduled command failed")

    async def on_done(task, response):
        notifications.append((task, response))

    service = SchedulerService(
        jarvis_engine=FailingJarvis(),
        db_path=db_path,
        on_task_done=on_done,
    )

    await service._check_and_run()

    assert attempts == ["тест"]
    assert notifications == []
    assert get_due_tasks(db_path) == []
    assert read_task_status(db_path, 1) == "failed"


def read_task_status(db_path, task_id):
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(db_path)) as conn:
        row = conn.execute(
            "SELECT status FROM scheduled_tasks WHERE id = ?",
            (task_id,),
        ).fetchone()

    return row[0]


async def test_scheduler_failed_tool_not_repeated(tmp_path, monkeypatch):
    from jarvis.core.engine import JarvisEngine

    monkeypatch.chdir(tmp_path)

    db_path = tmp_path / "scheduler.sqlite3"
    engine = JarvisEngine()
    tool = SchedulerTool(db_path=db_path)

    added = await tool.run(ToolRequest(
        name="scheduler",
        arguments={
            "action": "add",
            "delay_minutes": 0,
            "command": "инструмент nonexistent_test_tool",
        },
    ))

    assert added.success is True

    attempts = []
    notifications = []
    original_call = engine.tool_bridge.call

    async def tracked_call(*args, **kwargs):
        attempts.append(True)
        return await original_call(*args, **kwargs)

    monkeypatch.setattr(engine.tool_bridge, "call", tracked_call)

    async def on_done(task, response):
        notifications.append((task, response))

    service = SchedulerService(
        jarvis_engine=engine,
        db_path=db_path,
        on_task_done=on_done,
    )

    await service._check_and_run()
    await service._check_and_run()

    assert len(attempts) == 1
    assert notifications == []
    assert get_due_tasks(db_path) == []

    task_id = added.output["task_id"]
    assert read_task_status(db_path, task_id) == "failed"


async def test_scheduler_lists_failed_tasks(tmp_path):
    import sqlite3
    from contextlib import closing

    db_path = tmp_path / "scheduler.sqlite3"
    tool = SchedulerTool(db_path=db_path)

    added = await tool.run(ToolRequest(
        name="scheduler",
        arguments={
            "action": "add",
            "delay_minutes": 0,
            "command": "тест",
        },
    ))

    assert added.success is True

    task_id = added.output["task_id"]

    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET status = ? WHERE id = ?",
            ("failed", task_id),
        )
        conn.commit()

    result = await tool.run(ToolRequest(
        name="scheduler",
        arguments={"action": "list", "status": "failed"},
    ))

    assert result.success is True
    assert result.output["count"] == 1
    assert result.output["tasks"][0]["status"] == "failed"
