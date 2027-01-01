import re
import sqlite3
import json

from pathlib import Path
from enum import StrEnum
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import uuid4

from development_manager.execution.sandbox_diagnostics import (
    SandboxTestDiagnostic,
    parse_diagnostics,
    selected_test_ids,
    MAX_DIAGNOSTICS,
)

from development_manager.execution.testing_source_snapshot import TestSourceSnapshot

from development_manager.execution.testing_scheduler import TestSchedule
from development_manager.execution.testing_selector import SelectedTestFile


class ScheduleState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    TIMEOUT = "timeout"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class ScheduledTaskRecord:
    position: int
    task: SelectedTestFile
    state: ScheduleState
    attempt_id: str | None
    diagnostics: tuple[SandboxTestDiagnostic, ...] = ()


class TestScheduleStore:
    def __init__(self, path, schedule, *, create=False, owner_authorizer=None):
        if (
            type(schedule) is not TestSchedule
            or type(schedule.max_parallel) is not int
            or schedule.max_parallel != 1
            or type(schedule.tasks) is not tuple
            or not 1 <= len(schedule.tasks) <= 1500
            or any(type(task) is not SelectedTestFile for task in schedule.tasks)
        ):
            raise ValueError("Invalid schedule")

        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        self._path = Path(path).absolute()
        self._schedule = schedule

        if owner_authorizer is not None and not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        self._authorizer = owner_authorizer

        if create:
            with self._path.open("xb"):
                pass

            with self._transaction(initialize=True) as conn:
                conn.execute("""
                    CREATE TABLE schedule_meta (
                        id INTEGER PRIMARY KEY CHECK(id = 1),
                        digest TEXT NOT NULL,
                        approval_id TEXT,
                        execution_digest TEXT
                    )
                """)

                conn.execute("""
                    CREATE TABLE schedule_tasks (
                        position INTEGER PRIMARY KEY,
                        state TEXT NOT NULL,
                        attempt_id TEXT UNIQUE
                    )
                """)

                conn.execute(
                    "INSERT INTO schedule_meta VALUES (1, ?, NULL, NULL)",
                    (schedule.digest,),
                )

                conn.executemany(
                    "INSERT INTO schedule_tasks VALUES (?, 'queued', NULL)",
                    [(index,) for index in range(len(schedule.tasks))],
                )

                conn.execute("PRAGMA user_version = 1")

        else:
            with self._transaction():
                pass

    @contextmanager
    def _transaction(self, *, initialize=False):
        conn = sqlite3.connect(
            self._path.as_uri() + "?mode=rw",
            uri=True, timeout=10, isolation_level=None,
        )

        try:
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute("BEGIN IMMEDIATE")

            if not initialize:
                version = conn.execute("PRAGMA user_version").fetchone()[0]

                if version != 1:
                    raise RuntimeError("Invalid schedule schema")

                saved = conn.execute(
                    "SELECT digest FROM schedule_meta WHERE id = 1"
                ).fetchone()

                if saved != (self._schedule.digest,):
                    raise RuntimeError("Schedule identity mismatch")

                columns = {
                    row[1] for row in conn.execute(
                        "PRAGMA table_info(schedule_meta)"
                    )
                }

                if "approval_id" not in columns:
                    conn.execute(
                        "ALTER TABLE schedule_meta ADD COLUMN approval_id TEXT"
                    )

                if "execution_digest" not in columns:
                    conn.execute(
                        "ALTER TABLE schedule_meta ADD COLUMN execution_digest TEXT"
                    )

                self._execution_digest(conn)

                task_columns = {
                    row[1] for row in conn.execute(
                        "PRAGMA table_info(schedule_tasks)"
                    )
                }

                if "diagnostics" not in task_columns:
                    conn.execute(
                        "ALTER TABLE schedule_tasks "
                        "ADD COLUMN diagnostics TEXT NOT NULL DEFAULT '[]'"
                    )

                records = self._records(conn)

                if self._approval_id(conn) is None and any(
                    item.state is not ScheduleState.QUEUED
                    for item in records
                ):
                    raise RuntimeError("Unapproved execution state")

            yield conn
            conn.commit()

        except BaseException:
            conn.rollback()
            raise

        finally:
            conn.close()

    def _records(self, conn):
        rows = conn.execute("""
            SELECT position, state, attempt_id, diagnostics
            FROM schedule_tasks ORDER BY position
        """).fetchall()

        if [row[0] for row in rows] != list(range(len(self._schedule.tasks))):
            raise RuntimeError("Invalid schedule positions")

        records = []

        for position, state, attempt_id, payload in rows:
            state = ScheduleState(state)

            if state is ScheduleState.QUEUED:
                valid = attempt_id is None
            else:
                valid = type(attempt_id) is str and bool(
                    re.fullmatch(r"[a-f0-9]{32}", attempt_id)
                )

            if not valid:
                raise RuntimeError("Invalid task identity")

            task = self._schedule.tasks[position]

            diagnostics = self._decode_diagnostics(
                payload, task, state
            )

            records.append(ScheduledTaskRecord(
                position, task,
                state, attempt_id, diagnostics,
            ))

        if sum(item.state is ScheduleState.RUNNING for item in records) > 1:
            raise RuntimeError("Multiple active tasks")

        pending = False

        for record in records:
            if pending and record.state is not ScheduleState.QUEUED:
                raise RuntimeError("Invalid execution order")

            if record.state not in (
                ScheduleState.PASSED, ScheduleState.FAILED
            ):
                pending = True

        return tuple(records)

    def snapshot(self):
        with self._transaction() as conn:
            return self._records(conn)

    def claim_next(self, *, snapshot=None, platform=None):
        binding = None

        if snapshot is not None:
            if type(snapshot) is not TestSourceSnapshot:
                raise TypeError("Invalid source snapshot")

            binding = snapshot.bind(self._schedule)

        with self._transaction() as conn:
            if self._approval_id(conn) is None:
                raise RuntimeError("Schedule not approved")

            if self._execution_digest(conn) != binding:
                raise RuntimeError("Execution approval mismatch")

            records = self._records(conn)

            if any(item.state in (
                ScheduleState.RUNNING, ScheduleState.ERROR,
                ScheduleState.TIMEOUT, ScheduleState.BLOCKED,
            ) for item in records):
                return None

            for item in records:
                if item.state is ScheduleState.QUEUED:
                    if platform is not None and item.task.platform != platform:
                        return None

                    token = uuid4().hex

                    conn.execute("""
                        UPDATE schedule_tasks
                        SET state = 'running', attempt_id = ?
                        WHERE position = ?
                    """, (token, item.position))

                    return ScheduledTaskRecord(
                        item.position, item.task,
                        ScheduleState.RUNNING, token,
                    )

            return None

    def finish(self, position, attempt_id, state, *, diagnostics=()):
        if (
            type(diagnostics) is not tuple
            or len(diagnostics) > MAX_DIAGNOSTICS
            or any(
                type(item) is not SandboxTestDiagnostic
                for item in diagnostics
            )
        ):
            raise ValueError("Invalid diagnostics")

        if (
            type(position) is not int
            or type(state) is not ScheduleState
            or state in (ScheduleState.QUEUED, ScheduleState.RUNNING)
        ):
            raise ValueError("Invalid completion")

        with self._transaction() as conn:
            records = self._records(conn)

            if not 0 <= position < len(records):
                raise ValueError("Invalid task position")

            record = records[position]

            if (
                record.state is not ScheduleState.RUNNING
                or record.attempt_id != attempt_id
            ):
                raise RuntimeError("Attempt identity mismatch")

            payload = self._encode_diagnostics(diagnostics)

            self._decode_diagnostics(payload, record.task, state)

            conn.execute("""
                UPDATE schedule_tasks SET state = ?, diagnostics = ?
                WHERE position = ?
            """, (state.value, payload, position))

            return self._records(conn)[position]

    @staticmethod
    def _approval_id(conn):
        value = conn.execute(
            "SELECT approval_id FROM schedule_meta WHERE id = 1"
        ).fetchone()[0]

        if value is not None and (
            type(value) is not str
            or not re.fullmatch(r"[a-f0-9]{32}", value)
        ):
            raise RuntimeError("Invalid schedule approval")

        return value

    def approve(self, expected_digest, *, owner_context, snapshot=None):
        try:
            authorized = (
                self._authorizer is not None
                and self._authorizer(owner_context) is True
            )
        except Exception:
            authorized = False

        if not authorized:
            raise PermissionError("Owner authorization required")

        binding = None

        if snapshot is not None:
            if type(snapshot) is not TestSourceSnapshot:
                raise TypeError("Invalid source snapshot")

            binding = snapshot.bind(self._schedule)

        expected = binding if binding is not None else self._schedule.digest

        if expected_digest != expected:
            raise ValueError("Schedule approval mismatch")

        with self._transaction() as conn:
            existing = self._approval_id(conn)
            saved = self._execution_digest(conn)

            if saved is not None and saved != binding:
                raise RuntimeError("Execution approval mismatch")

            if existing is not None and saved == binding:
                return existing

            if any(
                item.state is not ScheduleState.QUEUED
                for item in self._records(conn)
            ):
                raise RuntimeError("Execution already started")

            approval_id = uuid4().hex

            conn.execute("""
                UPDATE schedule_meta
                SET approval_id = ?, execution_digest = ?
                WHERE id = 1
            """, (approval_id, binding))

            return approval_id

    @property
    def approved(self):
        with self._transaction() as conn:
            return self._approval_id(conn) is not None

    @staticmethod
    def _execution_digest(conn):
        value = conn.execute(
            "SELECT execution_digest FROM schedule_meta WHERE id = 1"
        ).fetchone()[0]

        if value is not None and (
            type(value) is not str
            or not re.fullmatch(r"[a-f0-9]{64}", value)
            or TestScheduleStore._approval_id(conn) is None
        ):
            raise RuntimeError("Invalid execution approval")

        return value

    def execution_approved(self, snapshot):
        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid source snapshot")

        expected = snapshot.bind(self._schedule)

        with self._transaction() as conn:
            return self._execution_digest(conn) == expected

    @property
    def schedule(self):
        return self._schedule

    @staticmethod
    def _encode_diagnostics(diagnostics):
        return json.dumps([
            {"kind": item.kind, "test_id": item.test_id}
            for item in diagnostics
        ], sort_keys=True, separators=(",", ":"))

    @staticmethod
    def _decode_diagnostics(payload, task, state):
        if type(payload) is not str or len(payload) > 32768:
            raise RuntimeError("Invalid diagnostic payload")

        try:
            diagnostics = parse_diagnostics(
                json.loads(payload),
                selected_test_ids(task.path, task.node_ids),
            )

            if (
                TestScheduleStore._encode_diagnostics(diagnostics) != payload
                or (
                    diagnostics
                    and state not in (
                        ScheduleState.FAILED,
                        ScheduleState.ERROR,
                        ScheduleState.BLOCKED,
                    )
                )
            ):
                raise ValueError("Invalid diagnostic evidence")

            return diagnostics

        except (ValueError, TypeError, RecursionError):
            raise RuntimeError("Invalid stored diagnostics") from None
