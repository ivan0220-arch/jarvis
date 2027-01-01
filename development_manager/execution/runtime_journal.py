from __future__ import annotations

import re
import sqlite3

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path

from development_manager.execution.runtime_health_monitor import (
    HealthFailure,
)


class RuntimeEventKind(StrEnum):
    STARTED = "started"
    EXITED = "exited"
    LAUNCH_FAILED = "launch_failed"
    RESTART_SCHEDULED = "restart_scheduled"
    STOPPED = "stopped"
    LOCKED_OUT = "locked_out"
    LOCK_BUSY = "lock_busy"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class RuntimeEvent:
    sequence: int
    created_at: str
    run_id: str
    kind: RuntimeEventKind
    instance_id: str | None
    pid: int | None
    exit_code: int | None
    health_failure: HealthFailure | None


def validate_id(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-f0-9]{32}", value
    ):
        raise ValueError("Invalid runtime identity")


class RuntimeJournal:
    def __init__(self, db_path, *, max_events=10000):
        if (
            type(max_events) is not int
            or not 1 <= max_events <= 100000
        ):
            raise ValueError("Invalid journal limit")

        self._path = Path(db_path).resolve()
        self._max_events = max_events

        with closing(self._connect()) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS runtime_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    instance_id TEXT,
                    pid INTEGER,
                    exit_code INTEGER,
                    health_failure TEXT
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS runtime_events_run
                ON runtime_events(run_id, sequence)
            """)

    def _connect(self):
        conn = sqlite3.connect(
            self._path, timeout=5.0
        )
        conn.row_factory = sqlite3.Row
        return conn

    def record(
        self, kind, *, run_id,
        instance_id=None, pid=None,
        exit_code=None, health_failure=None,
    ):
        if type(kind) is not RuntimeEventKind:
            raise ValueError("Invalid event kind")

        validate_id(run_id)

        if instance_id is not None:
            validate_id(instance_id)

        if pid is not None and (
            type(pid) is not int or not 1 <= pid <= 4294967295
        ):
            raise ValueError("Invalid PID")

        if (instance_id is None) != (pid is None):
            raise ValueError("Incomplete process identity")

        if kind in (
            RuntimeEventKind.STARTED,
            RuntimeEventKind.EXITED,
        ) and instance_id is None:
            raise ValueError("Process identity required")

        if kind is RuntimeEventKind.EXITED:
            if (
                type(exit_code) is not int
                or not -2147483648 <= exit_code <= 4294967295
            ):
                raise ValueError("Invalid exit code")

        elif exit_code is not None or health_failure is not None:
            raise ValueError("Unexpected exit details")

        if health_failure is not None and (
            type(health_failure) is not HealthFailure
        ):
            raise ValueError("Invalid health failure")

        created_at = datetime.now(timezone.utc).isoformat()

        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")

            cursor = conn.execute("""
                INSERT INTO runtime_events (
                    created_at, run_id, kind,
                    instance_id, pid, exit_code, health_failure
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                created_at,
                run_id,
                kind.value,
                instance_id,
                pid,
                exit_code,
                health_failure.value if health_failure else None,
            ))

            sequence = cursor.lastrowid

            conn.execute("""
                DELETE FROM runtime_events
                WHERE sequence <= (
                    SELECT sequence FROM runtime_events
                    ORDER BY sequence DESC
                    LIMIT 1 OFFSET ?
                )
            """, (self._max_events,))

        return RuntimeEvent(
            sequence, created_at, run_id, kind,
            instance_id, pid, exit_code, health_failure,
        )

    def list_recent(self, *, limit=100, run_id=None):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Invalid query limit")

        query = "SELECT * FROM runtime_events"
        params = []

        if run_id is not None:
            validate_id(run_id)
            query += " WHERE run_id = ?"
            params.append(run_id)

        query += " ORDER BY sequence DESC LIMIT ?"
        params.append(limit)

        with closing(self._connect()) as conn:
            rows = conn.execute(query, params).fetchall()

        return tuple(
            RuntimeEvent(
                row["sequence"],
                row["created_at"],
                row["run_id"],
                RuntimeEventKind(row["kind"]),
                row["instance_id"],
                row["pid"],
                row["exit_code"],
                HealthFailure(row["health_failure"])
                if row["health_failure"] is not None else None,
            )
            for row in rows
        )
