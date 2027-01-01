import re
import sqlite3

from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
    LinuxWorkerResult,
)
from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)


class LinuxWorkerQueueError(RuntimeError):
    pass


class LinuxWorkerQueueState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    FINISHED = "finished"


@dataclass(frozen=True, slots=True)
class LinuxWorkerQueueRecord:
    job: LinuxWorkerJob
    state: LinuxWorkerQueueState
    attempts: int
    attempt_id: str | None
    container_name: str | None
    result: LinuxWorkerResult | None = None
    container_fenced: bool = False



@dataclass(frozen=True, slots=True)
class LinuxWorkerQueueSummary:
    total: int
    queued: int
    running: int
    finished: int
    passed: int
    failed: int
    other: int
    active_job_id: str | None
    active_attempt: int | None
    active_has_container: bool
    active_fenced: bool


class LinuxWorkerQueueStore:
    MAX_JOBS = 128
    MAX_BYTES = 16 * 1024 * 1024
    MAX_ARCHIVE_JOBS = 2048
    MAX_ARCHIVE_BYTES = 128 * 1024 * 1024

    def __init__(self, path, *, create=False):
        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        self._path = Path(path).absolute()

        if create:
            with self._path.open("xb"):
                pass

            with self._transaction(initialize=True) as conn:
                conn.execute("""
                    CREATE TABLE linux_worker_jobs (
                        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                        job_id TEXT UNIQUE NOT NULL,
                        job_digest TEXT NOT NULL,
                        operation TEXT NOT NULL,
                        payload BLOB NOT NULL,
                        timeout_seconds INTEGER NOT NULL,
                        state TEXT NOT NULL,
                        attempts INTEGER NOT NULL,
                        attempt_id TEXT,
                        container_name TEXT,
                        container_fenced INTEGER NOT NULL DEFAULT 0,
                        result_state TEXT,
                        result_line INTEGER,
                        result_column INTEGER,
                        result_pytest_report BLOB,
                        archived INTEGER NOT NULL DEFAULT 0
                        CHECK (archived IN (0, 1)
                            AND (archived = 0 OR state = 'finished'))
                    )
                """)

                conn.execute("""
                    CREATE UNIQUE INDEX single_running_worker
                    ON linux_worker_jobs(state)
                    WHERE state = 'running'
                """)

                conn.execute("PRAGMA user_version = 1")

        else:
            with self._transaction() as conn:
                conn.execute(
                    "SELECT COUNT(*) FROM linux_worker_jobs"
                ).fetchone()

    @contextmanager
    def _transaction(self, *, initialize=False):
        conn = sqlite3.connect(
            self._path.as_uri() + "?mode=rw",
            uri=True,
            timeout=10,
            isolation_level=None,
        )

        conn.row_factory = sqlite3.Row

        try:
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute("BEGIN IMMEDIATE")

            if not initialize:
                version = conn.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]

                if version != 1:
                    raise LinuxWorkerQueueError("Invalid queue schema")

                columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info(linux_worker_jobs)"
                    )
                }

                if "container_fenced" not in columns:
                    conn.execute(
                        "ALTER TABLE linux_worker_jobs "
                        "ADD COLUMN container_fenced INTEGER "
                        "NOT NULL DEFAULT 0"
                    )

                if "result_pytest_report" not in columns:
                    conn.execute(
                        "ALTER TABLE linux_worker_jobs "
                        "ADD COLUMN result_pytest_report BLOB"
                    )

                if "archived" not in columns:
                    conn.execute(
                        "ALTER TABLE linux_worker_jobs "
                        "ADD COLUMN archived INTEGER NOT NULL DEFAULT 0 "
                        "CHECK (archived IN (0, 1) "
                        "AND (archived = 0 OR state = 'finished'))"
                    )

            yield conn
            conn.commit()

        except BaseException:
            conn.rollback()
            raise

        finally:
            conn.close()

    @staticmethod
    def _validate_result(job, result):
        if (
            type(result) is not LinuxWorkerResult
            or result.job_id != job.job_id
            or result.job_digest != job.digest
            or type(result.state) is not LinuxWorkerJobState
        ):
            raise LinuxWorkerQueueError("Result identity mismatch")

        for value in (result.line, result.column):
            if value is not None and (
                type(value) is not int
                or not 0 <= value <= 1000000
            ):
                raise LinuxWorkerQueueError("Invalid diagnostic")

        if result.state != LinuxWorkerJobState.FAILED and (
            result.line is not None
            or result.column is not None
        ):
            raise LinuxWorkerQueueError("Unexpected diagnostic")

        raw = result.pytest_report

        if job.operation == LinuxWorkerOperation.SYNTAX_CHECK:
            if raw is not None:
                raise LinuxWorkerQueueError(
                    "Unexpected pytest report"
                )
            return

        if result.line is not None or result.column is not None:
            raise LinuxWorkerQueueError(
                "Unexpected syntax diagnostic"
            )

        if result.state not in (
            LinuxWorkerJobState.PASSED,
            LinuxWorkerJobState.FAILED,
        ):
            if raw is not None:
                raise LinuxWorkerQueueError(
                    "Unexpected pytest report"
                )
            return

        if type(raw) is not bytes or not 1 <= len(raw) <= 32768:
            raise LinuxWorkerQueueError(
                "Invalid pytest report size"
            )

        from development_manager.execution.podman_sandbox_backend import (
            PodmanSandboxBackend,
        )
        from development_manager.execution.sandbox_process_runner import (
            SandboxProcessResult,
            SandboxExecutionError,
        )
        from development_manager.execution.automatic_testing import (
            AutomaticTestingService,
        )

        try:
            outcome = PodmanSandboxBackend._parse_result(
                SandboxProcessResult(0, raw)
            )
        except (ValueError, SandboxExecutionError):
            raise LinuxWorkerQueueError(
                "Invalid pytest report"
            ) from None

        classified = AutomaticTestingService._classify(outcome)

        if classified.value != result.state.value:
            raise LinuxWorkerQueueError(
                "Pytest result state mismatch"
            )

    @classmethod
    def _record(cls, row):
        if row is None:
            return None

        try:
            job = LinuxWorkerJob(
                LinuxWorkerOperation(row["operation"]),
                row["payload"],
                row["timeout_seconds"],
                row["job_id"],
            )

            if job.digest != row["job_digest"]:
                raise ValueError("Job digest mismatch")

            state = LinuxWorkerQueueState(row["state"])

            archived = row["archived"]

            if type(archived) is not int or archived not in (0, 1):
                raise ValueError("Invalid archive marker")

            if archived and state != LinuxWorkerQueueState.FINISHED:
                raise ValueError("Invalid archived state")
            attempts = row["attempts"]
            token = row["attempt_id"]
            container = row["container_name"]
            fenced = row["container_fenced"]

            if (
                type(fenced) is not int
                or fenced not in (0, 1)
                or (container is None and fenced != 0)
            ):
                raise ValueError("Invalid container fence")
            result = None

            if type(attempts) is not int or not 0 <= attempts <= 3:
                raise ValueError("Invalid attempts")

            if container is not None:
                PodmanSandboxCommand.validate_name(container)

            if row["result_state"] is not None:
                result = LinuxWorkerResult(
                    job.job_id,
                    job.digest,
                    LinuxWorkerJobState(row["result_state"]),
                    row["result_line"],
                    row["result_column"],
                    row["result_pytest_report"],
                )

                cls._validate_result(job, result)

            elif (
                row["result_line"] is not None
                or row["result_column"] is not None
                or row["result_pytest_report"] is not None
            ):
                raise ValueError("Unexpected result")

            if state == LinuxWorkerQueueState.QUEUED:
                if token is not None or container is not None or result is not None:
                    raise ValueError("Invalid queued state")

            elif state == LinuxWorkerQueueState.RUNNING:
                if (
                    type(token) is not str
                    or not re.fullmatch(r"[a-f0-9]{32}", token)
                    or attempts == 0
                    or result is not None
                ):
                    raise ValueError("Invalid running state")

            else:
                if (
                    attempts == 0
                    or token is not None
                    or container is not None
                    or result is None
                ):
                    raise ValueError("Invalid finished state")

            return LinuxWorkerQueueRecord(
                job, state, attempts, token, container, result,
                bool(fenced),
            )

        except (ValueError, TypeError, KeyError):
            raise LinuxWorkerQueueError("Invalid queue record") from None

    def _get(self, conn, job_id):
        return self._record(conn.execute("""
            SELECT * FROM linux_worker_jobs WHERE job_id = ?
        """, (job_id,)).fetchone())

    def get(self, job_id):
        with self._transaction() as conn:
            return self._get(conn, job_id)

    def current(self):
        with self._transaction() as conn:
            return self._record(conn.execute("""
                SELECT * FROM linux_worker_jobs
                WHERE state = 'running'
            """).fetchone())

    def enqueue(self, job):
        if type(job) is not LinuxWorkerJob:
            raise TypeError("Invalid worker job")

        with self._transaction() as conn:
            existing = self._get(conn, job.job_id)

            if existing is not None:
                if existing.job != job:
                    raise LinuxWorkerQueueError("Job identity conflict")

                return existing

            count, total = conn.execute("""
                SELECT COUNT(*), COALESCE(SUM(length(payload)), 0)
                FROM linux_worker_jobs WHERE archived = 0
            """).fetchone()

            if count >= self.MAX_JOBS:
                raise LinuxWorkerQueueError("Queue limit exceeded")

            if total + len(job.payload) > self.MAX_BYTES:
                raise LinuxWorkerQueueError("Storage limit exceeded")

            conn.execute("""
                INSERT INTO linux_worker_jobs (
                    job_id, job_digest, operation, payload,
                    timeout_seconds, state, attempts
                )
                VALUES (?, ?, ?, ?, ?, 'queued', 0)
            """, (
                job.job_id,
                job.digest,
                job.operation.value,
                job.payload,
                job.timeout_seconds,
            ))

            return self._get(conn, job.job_id)

    def claim_next(self):
        with self._transaction() as conn:
            if conn.execute("""
                SELECT 1 FROM linux_worker_jobs
                WHERE state = 'running'
            """).fetchone():
                return None

            record = self._record(conn.execute("""
                SELECT * FROM linux_worker_jobs
                WHERE state = 'queued'
                ORDER BY sequence
                LIMIT 1
            """).fetchone())

            if record is None:
                return None

            if record.attempts >= 3:
                raise LinuxWorkerQueueError("Attempt limit exceeded")

            conn.execute("""
                UPDATE linux_worker_jobs
                SET state = 'running',
                    attempts = attempts + 1,
                    attempt_id = ?
                WHERE job_id = ?
            """, (uuid4().hex, record.job.job_id))

            return self._get(conn, record.job.job_id)

    def _running(self, conn, job_id, attempt_id):
        record = self._get(conn, job_id)

        if (
            record is None
            or record.state != LinuxWorkerQueueState.RUNNING
            or record.attempt_id != attempt_id
        ):
            raise LinuxWorkerQueueError("Attempt identity mismatch")

        return record

    def reserve_container(
        self, job_id, attempt_id, name, *, fenced=False
    ):
        if type(fenced) is not bool:
            raise TypeError("Invalid fence marker")

        PodmanSandboxCommand.validate_name(name)

        with self._transaction() as conn:
            record = self._running(conn, job_id, attempt_id)

            if record.container_name is not None:
                raise LinuxWorkerQueueError("Container already reserved")

            conn.execute("""
                UPDATE linux_worker_jobs
                SET container_name = ?, container_fenced = ?
                WHERE job_id = ?
            """, (name, int(fenced), job_id))

    def confirm_container_removed(self, job_id, attempt_id, name):
        PodmanSandboxCommand.validate_name(name)

        with self._transaction() as conn:
            record = self._running(conn, job_id, attempt_id)

            if record.container_name != name:
                raise LinuxWorkerQueueError("Container identity mismatch")

            conn.execute("""
                UPDATE linux_worker_jobs
                SET container_name = NULL, container_fenced = 0
                WHERE job_id = ?
            """, (job_id,))

    def finish(self, job_id, attempt_id, result):
        with self._transaction() as conn:
            record = self._running(conn, job_id, attempt_id)

            if record.container_name is not None:
                raise LinuxWorkerQueueError("Container cleanup unverified")

            self._validate_result(record.job, result)

            conn.execute("""
                UPDATE linux_worker_jobs
                SET state = 'finished',
                    attempt_id = NULL,
                    result_state = ?,
                    result_line = ?,
                    result_column = ?,
                    result_pytest_report = ?
                WHERE job_id = ?
            """, (
                result.state.value,
                result.line,
                result.column,
                result.pytest_report,
                job_id,
            ))

            return self._get(conn, job_id)


    def requeue_interrupted(self, job_id, attempt_id):
        with self._transaction() as conn:
            record = self._running(conn, job_id, attempt_id)

            if record.container_name is not None:
                raise LinuxWorkerQueueError(
                    "Container cleanup unverified"
                )

            if record.job.operation not in (
                LinuxWorkerOperation.SYNTAX_CHECK,
                LinuxWorkerOperation.PYTEST,
            ):
                raise LinuxWorkerQueueError(
                    "Operation cannot be safely repeated"
                )

            exhausted = record.attempts >= 3

            conn.execute("""
                UPDATE linux_worker_jobs
                SET state = ?,
                    attempt_id = NULL,
                    result_state = ?,
                    result_line = NULL,
                    result_column = NULL,
                    result_pytest_report = NULL
                WHERE job_id = ?
            """, (
                "finished" if exhausted else "queued",
                "error" if exhausted else None,
                job_id,
            ))

            return self._get(conn, job_id)


    def summary(self):
        with self._transaction() as conn:
            states = {"queued": 0, "running": 0, "finished": 0}
            passed = failed = other = 0

            rows = conn.execute("""
                SELECT state, result_state, COUNT(*) AS n
                FROM linux_worker_jobs WHERE archived = 0
                GROUP BY state, result_state
            """)

            for row in rows:
                state = row["state"]
                result = row["result_state"]
                count = row["n"]

                if state not in states:
                    raise LinuxWorkerQueueError(
                        "Invalid queue state"
                    )

                states[state] += count

                if state == "finished":
                    try:
                        result = LinuxWorkerJobState(result)
                    except (ValueError, TypeError):
                        raise LinuxWorkerQueueError(
                            "Invalid result state"
                        ) from None

                    if result == LinuxWorkerJobState.PASSED:
                        passed += count
                    elif result == LinuxWorkerJobState.FAILED:
                        failed += count
                    else:
                        other += count

                elif result is not None:
                    raise LinuxWorkerQueueError(
                        "Unexpected result state"
                    )

            total = sum(states.values())

            if total > self.MAX_JOBS or states["running"] > 1:
                raise LinuxWorkerQueueError(
                    "Invalid queue counters"
                )

            active = self._record(conn.execute("""
                SELECT * FROM linux_worker_jobs
                WHERE state = 'running'
            """).fetchone())

            return LinuxWorkerQueueSummary(
                total=total,
                queued=states["queued"],
                running=states["running"],
                finished=states["finished"],
                passed=passed,
                failed=failed,
                other=other,
                active_job_id=active.job.job_id if active else None,
                active_attempt=active.attempts if active else None,
                active_has_container=(
                    active.container_name is not None
                    if active else False
                ),
                active_fenced=active.container_fenced if active else False,
            )

    @staticmethod
    def _archive_usage(conn):
        return tuple(conn.execute("""
            SELECT COUNT(*), COALESCE(SUM(
                length(payload) + COALESCE(length(result_pytest_report), 0)
            ), 0)
            FROM linux_worker_jobs WHERE archived = 1
        """).fetchone())

    def archive_summary(self):
        with self._transaction() as conn:
            count, total = self._archive_usage(conn)
            return {"total": count, "stored_bytes": total}

    def archive_finished(self, *, limit=32):
        if type(limit) is not int or not 1 <= limit <= 128:
            raise ValueError("Invalid archive limit")

        with self._transaction() as conn:
            rows = conn.execute("""
                SELECT * FROM linux_worker_jobs
                WHERE state = 'finished' AND archived = 0
                ORDER BY sequence LIMIT ?
            """, (limit,)).fetchall()

            records = [self._record(row) for row in rows]

            count, total = self._archive_usage(conn)

            added = sum(
                len(item.job.payload)
                + len(item.result.pytest_report or b"")
                for item in records
            )

            if (
                count + len(records) > self.MAX_ARCHIVE_JOBS
                or total + added > self.MAX_ARCHIVE_BYTES
            ):
                raise LinuxWorkerQueueError("Archive capacity exceeded")

            ids = tuple(item.job.job_id for item in records)

            conn.executemany("""
                UPDATE linux_worker_jobs
                SET archived = 1
                WHERE job_id = ? AND state = 'finished'
            """, [(job_id,) for job_id in ids])

            return ids
