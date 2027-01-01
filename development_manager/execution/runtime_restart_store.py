from __future__ import annotations

import json
import math
import sqlite3
import time

from contextlib import contextmanager
from dataclasses import dataclass, asdict
from pathlib import Path
from uuid import uuid4

from development_manager.execution.restart_policy import (
    RestartPolicy,
)


from development_manager.execution.runtime_boot_evidence import (
    BootEvidence,
    reboot_confirmed,
)


class RestartStoreError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class RestartBudgetSnapshot:
    consecutive_attempts: int
    recent_launches: int
    pending: bool
    locked_out: bool


@dataclass(frozen=True, slots=True)
class RestartStoreIdentity:
    store_id: str
    stop_generation: int


class RuntimeRestartStore:
    def __init__(
        self, db_path, policy=None, *,
        create=False, clock=time.time,
    ):
        self._path = Path(db_path).absolute()
        self._policy = RestartPolicy() if policy is None else policy
        self._clock = clock

        if type(self._policy) is not RestartPolicy:
            raise TypeError("Invalid restart policy")

        if type(create) is not bool or not callable(clock):
            raise TypeError("Invalid store configuration")

        self._config = json.dumps(
            asdict(self._policy), sort_keys=True
        )

        if create:
            with self._path.open("xb"):
                pass

            with self._transaction(initialize=True) as conn:
                conn.execute("""
                    CREATE TABLE restart_state (
                        id INTEGER PRIMARY KEY CHECK(id = 1),
                        config TEXT NOT NULL,
                        attempts INTEGER NOT NULL,
                        pending TEXT,
                        locked INTEGER NOT NULL,
                        last_time REAL
                    )
                """)

                conn.execute("""
                    CREATE TABLE launch_history (
                        token TEXT PRIMARY KEY NOT NULL,
                        started_at REAL NOT NULL
                    )
                """)

                conn.execute("""
                    INSERT INTO restart_state
                    VALUES (1, ?, 0, NULL, 0, NULL)
                """, (self._config,))

                conn.execute("PRAGMA user_version = 1")

        else:
            with self._transaction() as conn:
                self._state(conn)

    @contextmanager
    def _transaction(self, *, initialize=False):
        conn = sqlite3.connect(
            self._path.as_uri() + "?mode=rw",
            uri=True,
            timeout=10,
            isolation_level=None,
        )

        try:
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute("BEGIN IMMEDIATE")

            if not initialize:
                version = conn.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]

                if version != 1:
                    raise RestartStoreError("Invalid schema")

            conn.execute(
                "CREATE TABLE IF NOT EXISTS cleanup_receipts "
                "(token TEXT PRIMARY KEY NOT NULL)"
            )

            conn.execute(
                "CREATE TABLE IF NOT EXISTS boot_attempts "
                "(token TEXT PRIMARY KEY NOT NULL, "
                "machine_id TEXT NOT NULL, uptime_ms INTEGER NOT NULL)"
            )

            yield conn
            conn.commit()

        except BaseException:
            conn.rollback()
            raise

        finally:
            conn.close()

    @staticmethod
    def _identity(conn):
        conn.execute("""
            CREATE TABLE IF NOT EXISTS restart_identity (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                store_id TEXT NOT NULL,
                stop_generation INTEGER NOT NULL
            )
        """)

        row = conn.execute("""
            SELECT store_id, stop_generation
            FROM restart_identity WHERE id = 1
        """).fetchone()

        if row is None:
            row = (uuid4().hex, 0)

            conn.execute("""
                INSERT INTO restart_identity
                VALUES (1, ?, ?)
            """, row)

        identifier, generation = row

        if (
            type(identifier) is not str
            or len(identifier) != 32
            or any(c not in "0123456789abcdef" for c in identifier)
            or type(generation) is not int
            or not 0 <= generation < 2**63
        ):
            raise RestartStoreError("Invalid restart store identity")

        return RestartStoreIdentity(identifier, generation)

    def identity(self):
        with self._transaction() as conn:
            self._state(conn)
            return self._identity(conn)

    def _mark_stop(self, conn):
        identity = self._identity(conn)

        if identity.stop_generation >= 2**63 - 1:
            raise RestartStoreError("Stop generation exhausted")

        conn.execute("""
            UPDATE restart_identity
            SET stop_generation = ?
            WHERE id = 1
        """, (identity.stop_generation + 1,))

    def record_stop_request(self):
        with self._transaction() as conn:
            self._state(conn)
            self._mark_stop(conn)

    @property
    def db_path(self):
        return self._path

    def pending_attempt(self):
        with self._transaction() as conn:
            return self._state(conn)[1]

    def confirm_cleanup(self, token):
        with self._transaction() as conn:
            pending = self._state(conn)[1]

            if pending is None or token != pending:
                raise RestartStoreError("Cleanup identity mismatch")

            conn.execute(
                "INSERT OR IGNORE INTO cleanup_receipts VALUES (?)",
                (token,),
            )

    def recover_after_reboot(self, current):
        if type(current) is not BootEvidence:
            raise TypeError("Invalid boot evidence")

        with self._transaction() as conn:
            self._tick(conn)

            pending = self._state(conn)[1]

            if pending is None:
                return False

            row = conn.execute(
                "SELECT machine_id, uptime_ms "
                "FROM boot_attempts WHERE token = ?",
                (pending,),
            ).fetchone()

            if row is None:
                return False

            previous = BootEvidence(*row)

            if not reboot_confirmed(previous, current):
                return False

            conn.execute(
                "DELETE FROM cleanup_receipts WHERE token = ?",
                (pending,),
            )

            conn.execute(
                "DELETE FROM boot_attempts WHERE token = ?",
                (pending,),
            )

            conn.execute(
                "UPDATE restart_state SET pending = NULL WHERE id = 1"
            )

            self._check_budget(conn)

            return True

    def recover_verified(self):
        with self._transaction() as conn:
            self._tick(conn)

            pending = self._state(conn)[1]

            if pending is None:
                return False

            cursor = conn.execute(
                "DELETE FROM cleanup_receipts WHERE token = ?",
                (pending,),
            )

            if cursor.rowcount != 1:
                return False

            conn.execute(
                "UPDATE restart_state SET pending = NULL WHERE id = 1"
            )

            conn.execute(
                "DELETE FROM boot_attempts WHERE token = ?",
                (pending,),
            )

            self._check_budget(conn)

            return True

    def _state(self, conn):
        row = conn.execute("""
            SELECT config, attempts, pending, locked, last_time
            FROM restart_state WHERE id = 1
        """).fetchone()

        if row is None or row[0] != self._config:
            raise RestartStoreError("Restart configuration mismatch")

        return row[1:]

    def _tick(self, conn):
        now = self._clock()

        if (
            isinstance(now, bool)
            or not isinstance(now, (int, float))
            or not math.isfinite(now)
            or now < 0
        ):
            raise RestartStoreError("Invalid clock")

        _, _, _, last = self._state(conn)

        if last is not None and now < last:
            raise RestartStoreError("Clock moved backwards")

        conn.execute("""
            UPDATE restart_state
            SET last_time = ? WHERE id = 1
        """, (now,))

        conn.execute("""
            DELETE FROM launch_history WHERE started_at <= ?
        """, (now - self._policy.restart_window,))

        return now

    @staticmethod
    def _count(conn):
        return conn.execute(
            "SELECT COUNT(*) FROM launch_history"
        ).fetchone()[0]

    def _check_budget(self, conn):
        attempts, pending, locked, _ = self._state(conn)

        if pending is None and (
            attempts >= self._policy.max_consecutive_failures
            or self._count(conn) >= self._policy.max_restarts + 1
        ):
            conn.execute("""
                UPDATE restart_state SET locked = 1 WHERE id = 1
            """)
            return True

        return bool(locked)

    @property
    def policy(self):
        return self._policy

    def lock_out(self):
        with self._transaction() as conn:
            self._tick(conn)

            _, pending, _, _ = self._state(conn)

            if pending is not None:
                raise RestartStoreError("Pending launch exists")

            conn.execute(
                "UPDATE restart_state SET locked = 1 WHERE id = 1"
            )

    def snapshot(self):
        with self._transaction() as conn:
            attempts, pending, locked, _ = self._state(conn)

            return RestartBudgetSnapshot(
                consecutive_attempts=attempts,
                recent_launches=self._count(conn),
                pending=pending is not None,
                locked_out=bool(locked),
            )

    def reserve(
        self, *, boot_evidence=None, expected_identity=None
    ):
        if (
            expected_identity is not None
            and type(expected_identity) is not RestartStoreIdentity
        ):
            raise TypeError("Invalid expected store identity")
        if (
            boot_evidence is not None
            and type(boot_evidence) is not BootEvidence
        ):
            raise TypeError("Invalid boot evidence")

        with self._transaction() as conn:
            if (
                expected_identity is not None
                and self._identity(conn) != expected_identity
            ):
                raise RestartStoreError("Restart store identity changed")

            now = self._tick(conn)

            _, pending, _, _ = self._state(conn)

            if pending is not None:
                raise RestartStoreError("Pending launch exists")

            if self._check_budget(conn):
                return None

            token = uuid4().hex

            conn.execute("DELETE FROM boot_attempts")

            if boot_evidence is not None:
                conn.execute(
                    "INSERT INTO boot_attempts VALUES (?, ?, ?)",
                    (
                        token,
                        boot_evidence.machine_id,
                        boot_evidence.uptime_ms,
                    ),
                )


            conn.execute("""
                INSERT INTO launch_history VALUES (?, ?)
            """, (token, now))

            conn.execute("""
                UPDATE restart_state
                SET attempts = attempts + 1, pending = ?
                WHERE id = 1
            """, (token,))

            return token

    def recover_pending(self):
        with self._transaction() as conn:
            self._tick(conn)

            _, pending, _, _ = self._state(conn)

            if pending is None:
                return False

            conn.execute("""
                UPDATE restart_state SET pending = NULL WHERE id = 1
            """)

            conn.execute(
                "DELETE FROM cleanup_receipts WHERE token = ?",
                (pending,),
            )

            conn.execute(
                "DELETE FROM boot_attempts WHERE token = ?",
                (pending,),
            )

            self._check_budget(conn)

            return True

    def complete(
        self, token, exit_code, uptime, *,
        requested_stop=False,
    ):
        if type(exit_code) is not int or type(requested_stop) is not bool:
            raise ValueError("Invalid exit status")

        if (
            isinstance(uptime, bool)
            or not isinstance(uptime, (int, float))
            or not math.isfinite(uptime)
            or uptime < 0
        ):
            raise ValueError("Invalid uptime")

        with self._transaction() as conn:
            self._tick(conn)

            _, pending, _, _ = self._state(conn)

            if pending is None or token != pending:
                raise RestartStoreError("Launch token mismatch")

            conn.execute("""
                UPDATE restart_state SET pending = NULL WHERE id = 1
            """)

            conn.execute(
                "DELETE FROM cleanup_receipts WHERE token = ?",
                (pending,),
            )

            if requested_stop or exit_code == 0:
                self._mark_stop(conn)
                conn.execute("DELETE FROM launch_history")

                conn.execute("""
                    UPDATE restart_state
                    SET attempts = 0 WHERE id = 1
                """)

            elif uptime >= self._policy.stable_uptime:
                conn.execute("""
                    UPDATE restart_state
                    SET attempts = 0 WHERE id = 1
                """)

            conn.execute(
                "DELETE FROM boot_attempts WHERE token = ?",
                (pending,),
            )

            self._check_budget(conn)
