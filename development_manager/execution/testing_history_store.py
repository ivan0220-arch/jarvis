import json
import sqlite3

from pathlib import Path
from dataclasses import asdict, dataclass
from contextlib import contextmanager
from datetime import datetime, timezone

from development_manager.execution.testing_history import (
    TestHistoryEntry,
    TestHistoryCollector,
)
from development_manager.execution.testing_schedule_store import ScheduleState
from development_manager.execution.testing_profiles import TestPlatform
from development_manager.execution.sandbox_diagnostics import SandboxTestDiagnostic


@dataclass(frozen=True, slots=True)
class StoredTestHistory:
    sequence: int
    recorded_at: str
    entry: TestHistoryEntry


class TestHistoryStore:
    MAX_ENTRIES = 100000
    MAX_BYTES = 64 * 1024 * 1024
    MAX_PAYLOAD = 16384

    def __init__(self, path, *, create=False):
        if type(create) is not bool:
            raise TypeError("Invalid history creation option")

        self._path = Path(path).absolute()

        if create:
            with self._path.open("xb"):
                pass

            with self._transaction(initialize=True) as conn:
                conn.execute("""
                    CREATE TABLE test_history (
                        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                        attempt_id TEXT UNIQUE NOT NULL,
                        entry_digest TEXT NOT NULL,
                        execution_digest TEXT NOT NULL,
                        path TEXT NOT NULL,
                        recorded_at TEXT NOT NULL,
                        payload TEXT NOT NULL
                    )
                """)

                conn.execute(
                    "CREATE INDEX history_path ON test_history(path)"
                )

                conn.execute(
                    "CREATE INDEX history_execution ON test_history(execution_digest)"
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
                if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
                    raise RuntimeError("Invalid history schema")

            yield conn
            conn.commit()

        except BaseException:
            conn.rollback()
            raise

        finally:
            conn.close()

    @staticmethod
    def _serialize(entry):
        return json.dumps(
            asdict(entry),
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

    def capture(self, store, snapshot):
        entries = TestHistoryCollector.collect(store, snapshot)

        with self._transaction() as conn:
            count, size = conn.execute("""
                SELECT COUNT(*),
                    COALESCE(SUM(length(CAST(payload AS BLOB))), 0)
                FROM test_history
            """).fetchone()

            inserted = 0

            for entry in entries:
                payload = self._serialize(entry)
                length = len(payload.encode("utf-8"))

                existing = conn.execute("""
                    SELECT entry_digest, execution_digest, path, payload
                    FROM test_history WHERE attempt_id = ?
                """, (entry.attempt_id,)).fetchone()

                if existing is not None:
                    if existing != (
                        entry.digest,
                        entry.execution_digest,
                        entry.path,
                        payload,
                    ):
                        raise RuntimeError("History identity conflict")

                    continue

                if (
                    length > self.MAX_PAYLOAD
                    or count >= self.MAX_ENTRIES
                    or size + length > self.MAX_BYTES
                ):
                    raise RuntimeError("History storage limit exceeded")

                conn.execute("""
                    INSERT INTO test_history (
                        attempt_id, entry_digest, execution_digest,
                        path, recorded_at, payload
                    ) VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    entry.attempt_id,
                    entry.digest,
                    entry.execution_digest,
                    entry.path,
                    datetime.now(timezone.utc).isoformat(),
                    payload,
                ))

                count += 1
                size += length
                inserted += 1

            return inserted

    @staticmethod
    def _decode(row):
        sequence, attempt, digest, execution, path, recorded_at, raw = row

        try:
            if (
                type(sequence) is not int
                or sequence < 1
                or type(raw) is not str
                or len(raw.encode("utf-8")) > 16384
            ):
                raise ValueError("Invalid history payload")

            timestamp = datetime.fromisoformat(recorded_at)

            if timestamp.utcoffset() != timezone.utc.utcoffset(None):
                raise ValueError("Invalid history timestamp")

            data = json.loads(raw)

            data["platform"] = TestPlatform(data["platform"])
            data["state"] = ScheduleState(data["state"])
            data["diagnostics"] = tuple(
                SandboxTestDiagnostic(**item)
                for item in data["diagnostics"]
            )

            entry = TestHistoryEntry(**data)

            if (
                entry.digest != digest
                or entry.attempt_id != attempt
                or entry.execution_digest != execution
                or entry.path != path
                or TestHistoryStore._serialize(entry) != raw
            ):
                raise ValueError("History integrity mismatch")

            return StoredTestHistory(sequence, recorded_at, entry)

        except (ValueError, KeyError, TypeError, RecursionError):
            raise RuntimeError("Invalid stored test history") from None

    def list_recent(self, *, path=None, limit=100):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Invalid history limit")

        if path is not None and (
            type(path) is not str or len(path) > 240
        ):
            raise ValueError("Invalid history path")

        sql = """
            SELECT sequence, attempt_id, entry_digest,
                execution_digest, path, recorded_at, substr(payload, 1, 16385)
            FROM test_history
        """

        arguments = ()

        if path is not None:
            sql += " WHERE path = ?"
            arguments = (path,)

        sql += " ORDER BY sequence DESC LIMIT ?"

        with self._transaction() as conn:
            rows = conn.execute(
                sql, arguments + (limit,)
            ).fetchall()

            return tuple(self._decode(row) for row in rows)
