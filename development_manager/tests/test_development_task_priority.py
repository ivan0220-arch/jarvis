import json
import sqlite3

import pytest

from development_manager.execution.development_task import (
    DevelopmentTaskPriority as Priority,
    DevelopmentTaskState as State,
    DevelopmentTaskError,
)

from development_manager.execution.development_task_manager import (
    DevelopmentTaskManager,
)

from development_manager.execution.development_task_storage import (
    DevelopmentTaskStorage,
)


def create_task(manager, name, **kwargs):
    return manager.create(
        title=name,
        description="Development task",
        acceptance_criteria=("All tests pass",),
        **kwargs,
    )


def test_default_priority():
    manager = DevelopmentTaskManager()
    task = create_task(manager, "Default")

    assert task.priority == Priority.NORMAL


def test_priority_order():
    manager = DevelopmentTaskManager()

    assert (
        Priority.URGENT
        > Priority.HIGH
        > Priority.NORMAL
        > Priority.LOW
    )

    create_task(manager, "Low", priority=Priority.LOW)
    create_task(manager, "High", priority=Priority.HIGH)
    create_task(manager, "Urgent", priority=Priority.URGENT)
    create_task(manager, "Normal")

    assert [
        task.title
        for task in manager.list_prioritized()
    ] == ["Urgent", "High", "Normal", "Low"]


def test_equal_priority_preserves_order():
    manager = DevelopmentTaskManager()

    for name in ("First", "Second", "Third"):
        create_task(
            manager,
            name,
            priority=Priority.HIGH,
        )

    assert [
        task.title
        for task in manager.list_prioritized()
    ] == ["First", "Second", "Third"]


@pytest.mark.parametrize(
    "invalid",
    [None, "high", 999, True],
)
def test_invalid_priority(invalid):
    manager = DevelopmentTaskManager()

    with pytest.raises(DevelopmentTaskError):
        create_task(
            manager,
            "Invalid",
            priority=invalid,
        )

    assert manager.count() == 0


def test_priority_survives_transition():
    manager = DevelopmentTaskManager()

    task = create_task(
        manager,
        "Important",
        priority=Priority.HIGH,
    )

    updated = manager.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    assert updated.priority == Priority.HIGH


def test_priority_filter_by_state():
    manager = DevelopmentTaskManager()

    urgent = create_task(
        manager,
        "Urgent",
        priority=Priority.URGENT,
    )

    normal = create_task(manager, "Normal")

    manager.transition(
        urgent.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    assert manager.list_prioritized(
        State.CREATED
    ) == (normal,)


def test_priority_persistence(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    manager = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    task = create_task(
        manager,
        "Critical",
        priority=Priority.URGENT,
    )

    restarted = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    restored = restarted.get(task.task_id)

    assert restored.priority == Priority.URGENT
    assert restored == task


def test_legacy_snapshot_without_priority(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    storage = DevelopmentTaskStorage(path)
    manager = DevelopmentTaskManager(storage)

    task = create_task(manager, "Legacy task")

    conn = sqlite3.connect(path)

    try:
        row = conn.execute(
            """
            SELECT snapshot
            FROM development_task_history
            WHERE task_id = ?
            """,
            (task.task_id,),
        ).fetchone()

        data = json.loads(row[0])
        data.pop("priority")

        with conn:
            conn.execute(
                """
                UPDATE development_task_history
                SET snapshot = ?
                WHERE task_id = ?
                """,
                (json.dumps(data), task.task_id),
            )

    finally:
        conn.close()

    restored = storage.get(task.task_id)

    assert restored.priority == Priority.NORMAL


def test_persistent_priority_order(tmp_path):
    manager = DevelopmentTaskManager(
        DevelopmentTaskStorage(
            tmp_path / "tasks.sqlite3"
        )
    )

    create_task(manager, "Normal")
    create_task(manager, "Low", priority=Priority.LOW)
    create_task(manager, "Urgent", priority=Priority.URGENT)

    assert [
        task.title
        for task in manager.list_prioritized()
    ] == ["Urgent", "Normal", "Low"]
