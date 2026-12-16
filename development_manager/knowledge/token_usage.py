from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


MODEL_PRICING = {
    "deepseek-chat": {
        "input_offpeak": 0.15,
        "output_offpeak": 0.60,
        "input_peak": 0.30,
        "output_peak": 1.20,
    },
    "deepseek-reasoner": {
        "input_offpeak": 0.55,
        "output_offpeak": 2.19,
        "input_peak": 0.55,
        "output_peak": 2.19,
    },
}


@dataclass(slots=True)
class UsageRecord:
    agent: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    task_id: str
    created_at: datetime


class TokenUsageTracker:
    def __init__(
        self,
        db_path: Path | str = "development_manager/storage/data/token_usage.sqlite3",
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS token_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent TEXT NOT NULL,
                    model TEXT NOT NULL,
                    tokens_in INTEGER NOT NULL,
                    tokens_out INTEGER NOT NULL,
                    cost_usd REAL NOT NULL,
                    task_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_usage_agent ON token_usage(agent);
            """)
            conn.commit()

    def record(
        self,
        agent: str,
        model: str,
        tokens_in: int,
        tokens_out: int,
        task_id: str = "",
        is_peak: bool = False,
    ) -> float:
        pricing = MODEL_PRICING.get(model, MODEL_PRICING["deepseek-chat"])
        key_in = "input_peak" if is_peak else "input_offpeak"
        key_out = "output_peak" if is_peak else "output_offpeak"
        cost = (
            tokens_in / 1_000_000 * pricing[key_in]
            + tokens_out / 1_000_000 * pricing[key_out]
        )

        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO token_usage "
                "(agent, model, tokens_in, tokens_out, cost_usd, task_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    agent, model, tokens_in, tokens_out, cost,
                    task_id, datetime.now(timezone.utc).isoformat(),
                ),
            )
            conn.commit()
        return cost

    def total_cost(self, agent: str | None = None, days: int = 1) -> float:
        query = (
            "SELECT SUM(cost_usd) AS total FROM token_usage "
            "WHERE datetime(created_at) >= datetime('now', ?)"
        )
        params: tuple = (f"-{days} days",)
        if agent:
            query += " AND agent = ?"
            params = params + (agent,)
        with closing(self._connect()) as conn:
            row = conn.execute(query, params).fetchone()
        return float(row["total"] or 0.0)

    def total_tokens(self, agent: str | None = None, days: int = 1) -> dict[str, int]:
        query = (
            "SELECT SUM(tokens_in) AS tin, SUM(tokens_out) AS tout "
            "FROM token_usage WHERE datetime(created_at) >= datetime('now', ?)"
        )
        params: tuple = (f"-{days} days",)
        if agent:
            query += " AND agent = ?"
            params = params + (agent,)
        with closing(self._connect()) as conn:
            row = conn.execute(query, params).fetchone()
        return {"tokens_in": int(row["tin"] or 0), "tokens_out": int(row["tout"] or 0)}

    def stats_by_agent(self, days: int = 7) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT agent, COUNT(*) AS calls,
                       SUM(tokens_in) AS tin, SUM(tokens_out) AS tout,
                       SUM(cost_usd) AS cost
                FROM token_usage
                WHERE datetime(created_at) >= datetime('now', ?)
                GROUP BY agent ORDER BY cost DESC
                """,
                (f"-{days} days",),
            ).fetchall()
        return [dict(row) for row in rows]
