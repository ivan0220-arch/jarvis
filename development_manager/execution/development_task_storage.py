from __future__ import annotations

import json
import sqlite3

from contextlib import closing
from datetime import datetime
from pathlib import Path

from development_manager.execution.development_task import (
    DevelopmentTask,
    DevelopmentTaskState,
    DevelopmentTaskPriority,
    DevelopmentTaskError,
)


class DevelopmentTaskStorage:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

        with closing(self._connect()) as conn:
            with conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS development_task_history (
                        task_id TEXT NOT NULL,
                        version INTEGER NOT NULL,
                        snapshot TEXT NOT NULL,
                        PRIMARY KEY (task_id, version)
                    )
                """)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=10.0)

    @staticmethod
    def _encode(task):
        return json.dumps({
            "task_id": task.task_id,
            "title": task.title,
            "description": task.description,
            "acceptance_criteria": task.acceptance_criteria,
            "state": task.state.value,
            "priority": task.priority.value,
            "depends_on": task.depends_on,
            "created_at": task.created_at.isoformat(),
            "updated_at": task.updated_at.isoformat(),
            "reason": task.reason,
        }, ensure_ascii=False)

    @staticmethod
    def _decode(snapshot):
        data = json.loads(snapshot)
        data["state"] = DevelopmentTaskState(data["state"])
        data["created_at"] = datetime.fromisoformat(data["created_at"])
        data["updated_at"] = datetime.fromisoformat(data["updated_at"])
        data["acceptance_criteria"] = tuple(data["acceptance_criteria"])
        data["priority"] = DevelopmentTaskPriority(
            data.get("priority", DevelopmentTaskPriority.NORMAL)
        )
        data["depends_on"] = tuple(
            data.get("depends_on", ())
        )
        return DevelopmentTask(**data)

    def _latest(self, conn, task_id):
        row = conn.execute(
            """
            SELECT version, snapshot
            FROM development_task_history
            WHERE task_id = ?
            ORDER BY version DESC LIMIT 1
            """,
            (task_id,),
        ).fetchone()

        if row is None:
            raise DevelopmentTaskError(
                f"Development task not found: {task_id}"
            )

        return row[0], self._decode(row[1])

    def create(self, task):
        if task.state != DevelopmentTaskState.CREATED:
            raise DevelopmentTaskError(
                "New task must have CREATED state"
            )

        with closing(self._connect()) as conn:
            try:
                with conn:
                    conn.execute("BEGIN IMMEDIATE")

                    for dependency_id in task.depends_on:
                        self._latest(conn, dependency_id)

                    conn.execute(
                        """
                        INSERT INTO development_task_history
                        VALUES (?, 1, ?)
                        """,
                        (task.task_id, self._encode(task)),
                    )

            except sqlite3.IntegrityError as exc:
                raise DevelopmentTaskError(
                    f"Duplicate task ID: {task.task_id}"
                ) from exc

        return task

    def get(self, task_id):
        with closing(self._connect()) as conn:
            return self._latest(conn, task_id)[1]

    def transition(
        self,
        task_id,
        next_state,
        *,
        expected_state,
        reason=None,
    ):
        with closing(self._connect()) as conn:
            with conn:
                conn.execute("BEGIN IMMEDIATE")

                version, current = self._latest(conn, task_id)

                if current.state != expected_state:
                    raise DevelopmentTaskError(
                        "Task state conflict"
                    )

                if next_state == DevelopmentTaskState.RUNNING:
                    for dependency_id in current.depends_on:
                        _, dependency = self._latest(
                            conn, dependency_id
                        )

                        if dependency.state != DevelopmentTaskState.COMPLETED:
                            raise DevelopmentTaskError(
                                f"Unfinished dependency: {dependency_id}"
                            )

                updated = current.transition(
                    next_state,
                    reason=reason,
                )

                conn.execute(
                    """
                    INSERT INTO development_task_history
                    VALUES (?, ?, ?)
                    """,
                    (
                        task_id,
                        version + 1,
                        self._encode(updated),
                    ),
                )

                return updated

    def history(self, task_id):
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT snapshot
                FROM development_task_history
                WHERE task_id = ?
                ORDER BY version
                """,
                (task_id,),
            ).fetchall()

        if not rows:
            raise DevelopmentTaskError(
                f"Development task not found: {task_id}"
            )

        return tuple(self._decode(row[0]) for row in rows)

    def list_tasks(self, state=None):
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                SELECT h.snapshot
                FROM development_task_history AS h
                JOIN (
                    SELECT task_id,
                           MAX(version) AS latest_version,
                           MIN(rowid) AS first_row
                    FROM development_task_history
                    GROUP BY task_id
                ) AS latest
                ON h.task_id = latest.task_id
                AND h.version = latest.latest_version
                ORDER BY latest.first_row
            """).fetchall()

        tasks = tuple(self._decode(row[0]) for row in rows)

        return tuple(
            task for task in tasks
            if state is None or task.state == state
        )

    def count(self, state=None):
        return len(self.list_tasks(state))
