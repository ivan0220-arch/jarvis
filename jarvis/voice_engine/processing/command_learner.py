from __future__ import annotations

import sqlite3
from contextlib import closing
from difflib import SequenceMatcher
from pathlib import Path


class CommandLearner:
    """Запоминает соответствия «фраза → команда» в SQLite."""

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
                CREATE TABLE IF NOT EXISTS command_aliases (
                    phrase TEXT PRIMARY KEY,
                    command TEXT NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.commit()

    def learn(self, phrase: str, command: str) -> None:
        phrase = phrase.strip().lower()
        command = command.strip().lower()

        if not phrase or not command:
            raise ValueError("phrase and command must be non-empty")

        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO command_aliases (phrase, command)
                VALUES (?, ?)
                ON CONFLICT(phrase) DO UPDATE SET
                    command = excluded.command
                """,
                (phrase, command),
            )
            conn.commit()

    def lookup(self, phrase: str) -> str | None:
        phrase = phrase.strip().lower()

        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT command FROM command_aliases WHERE phrase = ?",
                (phrase,),
            ).fetchone()

            if row is None:
                return None

            conn.execute(
                "UPDATE command_aliases SET hit_count = hit_count + 1 "
                "WHERE phrase = ?",
                (phrase,),
            )
            conn.commit()

        return row["command"]

    def forget(self, phrase: str) -> bool:
        phrase = phrase.strip().lower()

        with closing(self._connect()) as conn:
            cursor = conn.execute(
                "DELETE FROM command_aliases WHERE phrase = ?",
                (phrase,),
            )
            conn.commit()

        return cursor.rowcount > 0

    def list_aliases(self) -> list[tuple[str, str, int]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT phrase, command, hit_count "
                "FROM command_aliases ORDER BY phrase"
            ).fetchall()

        return [
            (row["phrase"], row["command"], row["hit_count"])
            for row in rows
        ]

    def suggest(
        self, phrase: str, threshold: float = 0.6
    ) -> str | None:
        phrase = phrase.strip().lower()
        best: str | None = None
        best_score = threshold

        for known, command, _ in self.list_aliases():
            score = SequenceMatcher(None, phrase, known).ratio()
            if score > best_score:
                best_score = score
                best = command

        return best