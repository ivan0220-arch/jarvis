import sqlite3

from pathlib import Path
from contextlib import contextmanager, closing
from datetime import datetime
from dataclasses import asdict

from development_manager.knowledge.error_record import ErrorRecord


class ErrorRegistryError(RuntimeError):
    pass


class ErrorRegistry:
    MAX_RECORDS = 10000

    def __init__(self, path, *, create=False):
        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        self._path = Path(path).absolute()

        if create:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("xb"):
                pass

            with self._connect() as conn:
                conn.execute("""
                    CREATE TABLE errors (
                        error_id TEXT PRIMARY KEY NOT NULL,
                        task_id TEXT NOT NULL,
                        domain TEXT NOT NULL,
                        component TEXT NOT NULL,
                        error_code TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        expected TEXT NOT NULL,
                        observed TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                """)
                conn.execute("PRAGMA user_version = 1")
        else:
            with self._connect() as conn:
                self._validate(conn)

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(
            self._path.as_uri() + "?mode=rw",
            uri=True, timeout=10,
        )) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA synchronous = FULL")
            with conn:
                yield conn

    @staticmethod
    def _validate(conn):
        if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ErrorRegistryError("Invalid error registry schema")

    @staticmethod
    def _decode(row):
        if row is None:
            return None

        data = dict(row)
        data["created_at"] = datetime.fromisoformat(data["created_at"])
        return ErrorRecord(**data)

    def register(self, record):
        if type(record) is not ErrorRecord:
            raise TypeError("Invalid error record")

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._validate(conn)

            existing = self._decode(conn.execute(
                "SELECT * FROM errors WHERE error_id = ?",
                (record.error_id,),
            ).fetchone())

            if existing is not None:
                if existing != record:
                    raise ErrorRegistryError("Error identity conflict")
                return existing

            count = conn.execute(
                "SELECT COUNT(*) FROM errors"
            ).fetchone()[0]

            if count >= self.MAX_RECORDS:
                raise ErrorRegistryError("Error registry limit exceeded")

            data = asdict(record)
            data["created_at"] = record.created_at.isoformat(
                timespec="microseconds"
            )

            conn.execute("""
                INSERT INTO errors VALUES (
                    :error_id, :task_id, :domain, :component,
                    :error_code, :summary, :expected, :observed,
                    :created_at
                )
            """, data)

        return record

    def get(self, error_id):
        with self._connect() as conn:
            self._validate(conn)
            return self._decode(conn.execute(
                "SELECT * FROM errors WHERE error_id = ?",
                (error_id,),
            ).fetchone())

    def list_recent(self, limit=100):
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Invalid query limit")

        with self._connect() as conn:
            self._validate(conn)
            return tuple(self._decode(row) for row in conn.execute(
                "SELECT * FROM errors "
                "ORDER BY created_at DESC, error_id DESC LIMIT ?",
                (limit,),
            ))

    def find_related(self, record, *, exact=False, limit=100):
        if type(record) is not ErrorRecord:
            raise TypeError("Invalid error record")

        if type(exact) is not bool:
            raise TypeError("Invalid search mode")

        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Invalid query limit")

        query = """
            SELECT * FROM errors
            WHERE lower(domain) = ?
              AND component = ?
              AND upper(error_code) = ?
              AND error_id != ?
        """

        params = [
            record.domain.lower(),
            record.component,
            record.error_code.upper(),
            record.error_id,
        ]

        if exact:
            query += """
                AND summary = ?
                AND expected = ?
                AND observed = ?
            """
            params.extend([
                record.summary,
                record.expected,
                record.observed,
            ])

        query += " ORDER BY created_at DESC, error_id DESC LIMIT ?"
        params.append(limit)

        with self._connect() as conn:
            self._validate(conn)
            return tuple(
                self._decode(row)
                for row in conn.execute(query, params)
            )
