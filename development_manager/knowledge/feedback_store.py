from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(slots=True)
class FeedbackRecord:
    task_id: str
    rating: int | None
    is_correct: bool
    comment: str
    source: str
    created_at: datetime


class FeedbackStore:
    """Обратная связь по задачам: оценки, правильность, источник.

    Источники:
    - "human"    — человек явно оценил;
    - "approval" — grant/reject в ApprovalSystem;
    - "auto"     — автоматически (провал workflow и т.п.).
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
        with closing(self._connect()) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS feedback (
                    feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    rating INTEGER,
                    is_correct INTEGER NOT NULL,
                    comment TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'human',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_feedback_task
                    ON feedback(task_id);

                CREATE INDEX IF NOT EXISTS idx_feedback_correct
                    ON feedback(is_correct);
                """
            )
            conn.commit()

    def add(
        self,
        task_id: str,
        is_correct: bool,
        rating: int | None = None,
        comment: str = "",
        source: str = "human",
    ) -> None:
        if rating is not None and not (1 <= rating <= 5):
            raise ValueError("rating must be 1..5 or None")

        created_at = datetime.now(timezone.utc).isoformat()

        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO feedback
                    (task_id, rating, is_correct, comment,
                     source, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    rating,
                    int(is_correct),
                    comment,
                    source,
                    created_at,
                ),
            )
            conn.commit()

    def get_for_task(self, task_id: str) -> list[FeedbackRecord]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM feedback WHERE task_id = ? "
                "ORDER BY feedback_id",
                (task_id,),
            ).fetchall()

        return [self._row_to_record(row) for row in rows]

    def correctness_rate(
        self, task_ids: list[str] | None = None
    ) -> float:
        query = "SELECT is_correct FROM feedback"
        params: tuple = ()

        if task_ids:
            placeholders = ",".join("?" * len(task_ids))
            query += f" WHERE task_id IN ({placeholders})"
            params = tuple(task_ids)

        with closing(self._connect()) as conn:
            rows = conn.execute(query, params).fetchall()

        if not rows:
            return 0.0

        correct = sum(1 for row in rows if row["is_correct"])
        return correct / len(rows)

    def average_rating(
        self, task_ids: list[str] | None = None
    ) -> float:
        query = "SELECT rating FROM feedback WHERE rating IS NOT NULL"
        params: tuple = ()

        if task_ids:
            placeholders = ",".join("?" * len(task_ids))
            query += f" AND task_id IN ({placeholders})"
            params = tuple(task_ids)

        with closing(self._connect()) as conn:
            rows = conn.execute(query, params).fetchall()

        if not rows:
            return 0.0

        return sum(row["rating"] for row in rows) / len(rows)

    def count(self) -> int:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM feedback"
            ).fetchone()
        return int(row["c"])

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> FeedbackRecord:
        return FeedbackRecord(
            task_id=row["task_id"],
            rating=row["rating"],
            is_correct=bool(row["is_correct"]),
            comment=row["comment"],
            source=row["source"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )