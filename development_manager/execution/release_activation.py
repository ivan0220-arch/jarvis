from __future__ import annotations

import hashlib
import json
import re
import sqlite3

from contextlib import contextmanager
from dataclasses import dataclass, asdict
from pathlib import Path
from uuid import uuid4

from development_manager.execution.release_manager import (
    ReleaseManager,
)

from development_manager.execution.release_validator import (
    ReleaseValidator,
    ValidatedRelease,
)


class ReleaseActivationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ActivationSnapshot:
    active_release_id: str | None
    previous_release_id: str | None
    generation: int


@dataclass(frozen=True, slots=True)
class ResolvedActiveRelease:
    snapshot: ActivationSnapshot
    release: ValidatedRelease


@dataclass(frozen=True, slots=True)
class ActivationPlan:
    release_id: str
    suite_digest: str
    baseline: ActivationSnapshot

    @property
    def digest(self):
        return hashlib.sha256(
            json.dumps(
                asdict(self),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class ActivationReceipt:
    activation_id: str
    release_id: str
    previous_release_id: str | None
    generation: int


class ReleaseActivationService:
    def __init__(
        self,
        db_path,
        registry,
        validator,
        *,
        required_suite_digest,
        owner_authorizer,
        create=False,
    ):
        if type(registry) is not ReleaseManager:
            raise TypeError("Invalid release registry")

        if type(validator) is not ReleaseValidator:
            raise TypeError("Invalid validator")

        if not isinstance(required_suite_digest, str) or not re.fullmatch(
            r"[a-f0-9]{64}", required_suite_digest
        ):
            raise ValueError("Invalid suite digest")

        if not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        if type(create) is not bool:
            raise TypeError("Invalid creation option")

        self._path = Path(db_path).absolute()
        self._registry = registry
        self._validator = validator
        self._suite_digest = required_suite_digest
        self._owner_authorizer = owner_authorizer

        if create:
            with self._path.open("xb"):
                pass

            with self._transaction(
                write=True, initialize=True
            ) as conn:
                conn.execute("""
                    CREATE TABLE activation_state (
                        id INTEGER PRIMARY KEY CHECK(id = 1),
                        active_release_id TEXT,
                        previous_release_id TEXT,
                        generation INTEGER NOT NULL
                    )
                """)

                conn.execute("""
                    CREATE TABLE activation_history (
                        activation_id TEXT PRIMARY KEY NOT NULL,
                        release_id TEXT NOT NULL,
                        previous_release_id TEXT,
                        generation INTEGER UNIQUE NOT NULL
                    )
                """)

                conn.execute("""
                    INSERT INTO activation_state
                    VALUES (1, NULL, NULL, 0)
                """)

                conn.execute("PRAGMA user_version = 1")

        else:
            with self._transaction() as conn:
                self._snapshot(conn)

    @contextmanager
    def _transaction(self, *, write=False, initialize=False):
        conn = sqlite3.connect(
            self._path.as_uri() + "?mode=rw",
            uri=True,
            timeout=10,
            isolation_level=None,
        )

        try:
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute(
                "BEGIN IMMEDIATE" if write else "BEGIN"
            )

            if not initialize:
                version = conn.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]

                if version != 1:
                    raise ReleaseActivationError("Invalid schema")

            yield conn
            conn.commit()

        except BaseException:
            conn.rollback()
            raise

        finally:
            conn.close()

    def _authorize(self, context):
        try:
            allowed = self._owner_authorizer(context) is True
        except Exception:
            allowed = False

        if not allowed:
            raise ReleaseActivationError("Owner authorization required")

    @staticmethod
    def _snapshot(conn):
        row = conn.execute("""
            SELECT active_release_id,
                   previous_release_id,
                   generation
            FROM activation_state
            WHERE id = 1
        """).fetchone()

        if row is None:
            raise ReleaseActivationError("Missing activation state")

        return ActivationSnapshot(*row)

    def snapshot(self, *, owner_context):
        self._authorize(owner_context)

        with self._transaction() as conn:
            return self._snapshot(conn)

    def _verify_release_data(self, release_id, owner_context):
        release = self._registry.get_release(
            release_id,
            owner_context=owner_context,
        )

        if release is None:
            raise ReleaseActivationError("Release not registered")

        if release.suite_digest != self._suite_digest:
            raise ReleaseActivationError("Test suite changed")

        validated = self._validator.validate(
            release.receipt,
            release_id,
        )

        return release, validated

    def _verify_release(self, release_id, owner_context):
        release, _ = self._verify_release_data(
            release_id, owner_context
        )
        return release

    def resolve_active(self, *, owner_context):
        self._authorize(owner_context)

        with self._transaction() as conn:
            current = self._snapshot(conn)

            if current.active_release_id is None:
                raise ReleaseActivationError("No active release")

            _, validated = self._verify_release_data(
                current.active_release_id, owner_context
            )

            self._authorize(owner_context)

            return ResolvedActiveRelease(
                snapshot=current,
                release=validated,
            )

    def prepare(self, release_id, *, owner_context):
        self._authorize(owner_context)

        self._verify_release(
            release_id,
            owner_context,
        )

        baseline = self.snapshot(
            owner_context=owner_context,
        )

        if baseline.active_release_id == release_id:
            raise ReleaseActivationError("Release already active")

        return ActivationPlan(
            release_id=release_id,
            suite_digest=self._suite_digest,
            baseline=baseline,
        )

    def activate(
        self,
        plan,
        expected_digest,
        *,
        owner_context,
    ):
        self._authorize(owner_context)

        if (
            type(plan) is not ActivationPlan
            or plan.digest != expected_digest
            or plan.suite_digest != self._suite_digest
        ):
            raise ReleaseActivationError("Activation approval mismatch")

        with self._transaction(write=True) as conn:
            current = self._snapshot(conn)

            if current != plan.baseline:
                raise ReleaseActivationError("Activation state changed")

            if current.active_release_id == plan.release_id:
                raise ReleaseActivationError("Release already active")

            self._verify_release(
                plan.release_id,
                owner_context,
            )

            self._authorize(owner_context)

            activation_id = uuid4().hex
            generation = current.generation + 1

            conn.execute("""
                INSERT INTO activation_history
                VALUES (?, ?, ?, ?)
            """, (
                activation_id,
                plan.release_id,
                current.active_release_id,
                generation,
            ))

            conn.execute("""
                UPDATE activation_state
                SET active_release_id = ?,
                    previous_release_id = ?,
                    generation = ?
                WHERE id = 1
            """, (
                plan.release_id,
                current.active_release_id,
                generation,
            ))

            return ActivationReceipt(
                activation_id=activation_id,
                release_id=plan.release_id,
                previous_release_id=current.active_release_id,
                generation=generation,
            )


    def prepare_rollback(self, *, owner_context):
        self._authorize(owner_context)

        current = self.snapshot(owner_context=owner_context)

        if current.active_release_id is None:
            raise ReleaseActivationError("No active release")

        if current.previous_release_id is not None:
            self._verify_release(
                current.previous_release_id, owner_context
            )

        return ActivationRollbackPlan(
            baseline=current,
            suite_digest=self._suite_digest,
        )

    def resolve_rollback_target(self, plan, *, owner_context):
        self._authorize(owner_context)

        if (
            type(plan) is not ActivationRollbackPlan
            or plan.suite_digest != self._suite_digest
        ):
            raise ReleaseActivationError("Invalid rollback plan")

        with self._transaction() as conn:
            current = self._snapshot(conn)

            if current != plan.baseline:
                raise ReleaseActivationError("Activation state changed")

            target = current.previous_release_id

            if (
                current.active_release_id is None
                or target is None
                or target == current.active_release_id
            ):
                raise ReleaseActivationError("No previous release")

            _, validated = self._verify_release_data(
                target,
                owner_context,
            )

            self._authorize(owner_context)

            return ResolvedActiveRelease(
                snapshot=ActivationSnapshot(
                    active_release_id=target,
                    previous_release_id=None,
                    generation=current.generation + 1,
                ),
                release=validated,
            )

    def rollback(self, plan, expected_digest, *, owner_context):
        self._authorize(owner_context)

        if (
            type(plan) is not ActivationRollbackPlan
            or plan.digest != expected_digest
            or plan.suite_digest != self._suite_digest
        ):
            raise ReleaseActivationError("Rollback approval mismatch")

        with self._transaction(write=True) as conn:
            return self._rollback_in_transaction(
                conn, plan, expected_digest,
                owner_context=owner_context,
            )

    def _rollback_in_transaction(
        self, conn, plan, expected_digest, *, owner_context
    ):

        if (
            type(plan) is not ActivationRollbackPlan
            or plan.digest != expected_digest
            or plan.suite_digest != self._suite_digest
        ):
            raise ReleaseActivationError("Rollback approval mismatch")

        current = self._snapshot(conn)

        if current != plan.baseline:
            raise ReleaseActivationError("Activation state changed")

        if current.active_release_id is None:
            raise ReleaseActivationError("No active release")

        target = current.previous_release_id

        if target is not None:
            self._verify_release(target, owner_context)

        self._authorize(owner_context)

        rollback_id = uuid4().hex
        generation = current.generation + 1

        conn.execute("""
            CREATE TABLE IF NOT EXISTS release_rollback_history (
                rollback_id TEXT PRIMARY KEY NOT NULL,
                failed_release_id TEXT NOT NULL,
                restored_release_id TEXT,
                generation INTEGER UNIQUE NOT NULL
            )
        """)

        conn.execute("""
            INSERT INTO release_rollback_history
            VALUES (?, ?, ?, ?)
        """, (
            rollback_id, current.active_release_id,
            target, generation,
        ))

        conn.execute("""
            UPDATE activation_state
            SET active_release_id = ?,
                previous_release_id = NULL,
                generation = ?
            WHERE id = 1
        """, (target, generation))

        return ActivationRollbackReceipt(
            rollback_id=rollback_id,
            failed_release_id=current.active_release_id,
            restored_release_id=target,
            generation=generation,
        )


@dataclass(frozen=True, slots=True)
class ActivationRollbackPlan:
    baseline: ActivationSnapshot
    suite_digest: str

    @property
    def digest(self):
        return hashlib.sha256(
            json.dumps(
                {
                    "operation": "rollback",
                    "plan": asdict(self),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class ActivationRollbackReceipt:
    rollback_id: str
    failed_release_id: str
    restored_release_id: str | None
    generation: int
