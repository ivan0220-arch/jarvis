from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from development_manager.core.tool import Tool, ToolRequest, ToolResult


class SchedulerTool(Tool):
    """Планировщик отложенных задач.

    Аргументы:
    - action: "add" | "list" | "cancel"
    - delay_minutes: задержка в минутах (для add)
    - command: команда/задача (для add)
    - task_id: ID задачи (для cancel)
    """

    name = "scheduler"

    def __init__(self, db_path: Path | str = "development_manager/storage/data/scheduler.sqlite3") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS scheduled_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    command TEXT NOT NULL,
                    run_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );
                """
            )
            conn.commit()

    async def run(self, request: ToolRequest) -> ToolResult:
        action = request.arguments.get("action", "list")

        if action == "add":
            return self._add(request)
        elif action == "list":
            return self._list(request.arguments.get("status", "pending"))
        elif action == "cancel":
            return self._cancel(request)
        else:
            return ToolResult(
                tool=self.name,
                success=False,
                error=f"Unknown action: {action}",
            )

    def _add(self, request: ToolRequest) -> ToolResult:
        delay = request.arguments.get("delay_minutes")
        command = request.arguments.get("command")

        if delay is None or not command:
            return ToolResult(
                tool=self.name,
                success=False,
                error="Arguments 'delay_minutes' and 'command' are required",
            )

        run_at = (datetime.now(timezone.utc) + timedelta(minutes=int(delay))).isoformat()
        created_at = datetime.now(timezone.utc).isoformat()

        with closing(self._connect()) as conn:
            cursor = conn.execute(
                "INSERT INTO scheduled_tasks (command, run_at, created_at) VALUES (?, ?, ?)",
                (command, run_at, created_at),
            )
            task_id = cursor.lastrowid
            conn.commit()

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "task_id": task_id,
                "command": command,
                "run_at": run_at,
                "delay_minutes": int(delay),
            },
        )

    def _list(self, status: str = "pending") -> ToolResult:
        if status not in ("pending", "done", "cancelled", "failed"):
            return ToolResult(
                tool=self.name,
                success=False,
                error=f"Unknown status: {status}",
            )

        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM scheduled_tasks WHERE status = ? ORDER BY run_at",
                (status,),
            ).fetchall()

        tasks = [
            {
                "task_id": row["id"],
                "command": row["command"],
                "run_at": row["run_at"],
                "status": row["status"],
            }
            for row in rows
        ]

        return ToolResult(
            tool=self.name,
            success=True,
            output={"tasks": tasks, "count": len(tasks)},
        )

    def _cancel(self, request: ToolRequest) -> ToolResult:
        task_id = request.arguments.get("task_id")
        if task_id is None:
            return ToolResult(
                tool=self.name,
                success=False,
                error="Argument 'task_id' is required",
            )

        with closing(self._connect()) as conn:
            cursor = conn.execute(
                "UPDATE scheduled_tasks SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
                (int(task_id),),
            )
            conn.commit()
            cancelled = cursor.rowcount > 0

        if not cancelled:
            return ToolResult(
                tool=self.name,
                success=False,
                error=f"Task {task_id} not found or already completed",
            )

        return ToolResult(
            tool=self.name,
            success=True,
            output={"task_id": task_id, "status": "cancelled"},
        )


def get_due_tasks(db_path: Path | str) -> list[dict[str, Any]]:
    """Возвращает задачи, которые пора выполнить (для фонового сервиса)."""
    path = Path(db_path)
    if not path.exists():
        return []

    now = datetime.now(timezone.utc).isoformat()

    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM scheduled_tasks WHERE status = 'pending' AND run_at <= ?",
            (now,),
        ).fetchall()

    return [
        {
            "task_id": row["id"],
            "command": row["command"],
            "run_at": row["run_at"],
        }
        for row in rows
    ]


def mark_task_done(db_path: Path | str, task_id: int) -> None:
    """Отмечает задачу как выполненную."""
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET status = 'done' WHERE id = ? AND status = 'pending'",
            (task_id,),
        )
        conn.commit()


def mark_task_failed(db_path: Path | str, task_id: int) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE scheduled_tasks SET status = 'failed' "
            "WHERE id = ? AND status = 'pending'",
            (task_id,),
        )
        conn.commit()
