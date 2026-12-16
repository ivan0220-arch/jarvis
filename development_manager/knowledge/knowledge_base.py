from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class TaskRecord:
    task_id: str
    agent: str
    description: str
    success: bool
    output: Any
    error: str | None
    created_at: datetime


class KnowledgeBase:
    """Постоянная память проекта на SQLite.

    Таблицы:
    - tasks: история задач (task_id, agent, success, output, error)
    - notes: произвольные заметки (scope, key, value) — архитектурные
      решения, рецепты, наблюдения.
    """

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    agent TEXT NOT NULL,
                    description TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    output TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_tasks_agent
                    ON tasks(agent);

                CREATE INDEX IF NOT EXISTS idx_tasks_success
                    ON tasks(success);

                CREATE TABLE IF NOT EXISTS notes (
                    note_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scope TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_notes_scope
                    ON notes(scope);
                """
            )

    # ---------- tasks ----------

    def record_task(
        self,
        task_id: str,
        agent: str,
        description: str,
        success: bool,
        output: Any = None,
        error: str | None = None,
    ) -> None:
        created_at = datetime.now(timezone.utc).isoformat()
        output_json = json.dumps(
            output, ensure_ascii=False, default=str
        ) if output is not None else None

        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO tasks
                    (task_id, agent, description, success,
                     output, error, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    agent,
                    description,
                    int(success),
                    output_json,
                    error,
                    created_at,
                ),
            )

    def get_task(self, task_id: str) -> TaskRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()

        return self._row_to_task(row) if row else None

    def list_recent(
        self, limit: int = 50
    ) -> list[TaskRecord]:
        if limit < 1:
            raise ValueError("limit must be greater than zero")

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM tasks
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [self._row_to_task(row) for row in rows]

    def find_failures(
        self, agent: str | None = None
    ) -> list[TaskRecord]:
        query = "SELECT * FROM tasks WHERE success = 0"
        params: tuple = ()

        if agent is not None:
            query += " AND agent = ?"
            params = (agent,)

        query += " ORDER BY created_at DESC"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        return [self._row_to_task(row) for row in rows]

    def count_tasks(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM tasks"
            ).fetchone()
        return int(row["c"])

    # ---------- notes ----------

    def add_note(self, scope: str, key: str, value: str) -> None:
        created_at = datetime.now(timezone.utc).isoformat()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO notes (scope, key, value, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (scope, key, value, created_at),
            )

    def get_notes(self, scope: str) -> list[tuple[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT key, value FROM notes
                WHERE scope = ?
                ORDER BY note_id
                """,
                (scope,),
            ).fetchall()

        return [(row["key"], row["value"]) for row in rows]

    # ---------- helpers ----------

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> TaskRecord:
        output = (
            json.loads(row["output"])
            if row["output"] is not None
            else None
        )

        return TaskRecord(
            task_id=row["task_id"],
            agent=row["agent"],
            description=row["description"],
            success=bool(row["success"]),
            output=output,
            error=row["error"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )