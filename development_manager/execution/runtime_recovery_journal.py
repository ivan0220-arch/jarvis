from __future__ import annotations

import json
import re

from dataclasses import asdict

from development_manager.execution.release_activation import (
    ReleaseActivationService,
    ReleaseActivationError,
    ActivationSnapshot,
    ActivationRollbackPlan,
    ActivationRollbackReceipt,
)

from development_manager.execution.runtime_recovery import (
    RuntimeRecoveryPlan,
)


class RuntimeRecoveryJournal:
    def __init__(self, activation):
        if type(activation) is not ReleaseActivationService:
            raise TypeError("Invalid activation service")

        self._activation = activation

    def commit(self, plan, expected_digest, *, owner_context):
        service = self._activation
        service._authorize(owner_context)

        if (
            type(plan) is not RuntimeRecoveryPlan
            or type(plan.rollback) is not ActivationRollbackPlan
            or type(plan.rollback.baseline) is not ActivationSnapshot
            or plan.digest != expected_digest
            or plan.rollback.suite_digest != service._suite_digest
        ):
            raise ReleaseActivationError("Recovery approval mismatch")

        for digest in (
            plan.active_image_digest,
            plan.fallback_image_digest,
        ):
            if not isinstance(digest, str) or not re.fullmatch(
                r"[a-f0-9]{64}", digest
            ):
                raise ReleaseActivationError("Invalid image digest")

        baseline = plan.rollback.baseline
        target = baseline.previous_release_id

        if (
            baseline.active_release_id is None
            or target is None
            or target == baseline.active_release_id
        ):
            raise ReleaseActivationError("Invalid recovery target")

        serialized = json.dumps(
            asdict(plan),
            sort_keys=True,
            separators=(",", ":"),
        )

        with service._transaction(write=True) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS runtime_recovery_commits (
                    plan_digest TEXT PRIMARY KEY NOT NULL,
                    plan_json TEXT NOT NULL,
                    rollback_id TEXT UNIQUE NOT NULL
                )
            """)

            row = conn.execute("""
                SELECT plan_json, rollback_id
                FROM runtime_recovery_commits
                WHERE plan_digest = ?
            """, (expected_digest,)).fetchone()

            if row is not None:
                return self._verify_committed(
                    conn, plan, serialized, row, owner_context
                )

            receipt = service._rollback_in_transaction(
                conn,
                plan.rollback,
                plan.rollback.digest,
                owner_context=owner_context,
            )

            conn.execute("""
                INSERT INTO runtime_recovery_commits
                VALUES (?, ?, ?)
            """, (
                expected_digest,
                serialized,
                receipt.rollback_id,
            ))

            conn.execute("""
                CREATE TABLE IF NOT EXISTS runtime_recovery_launches (
                    plan_digest TEXT PRIMARY KEY NOT NULL,
                    state TEXT NOT NULL,
                    store_id TEXT,
                    stop_generation INTEGER,
                    store_path TEXT
                )
            """)

            conn.execute("""
                INSERT INTO runtime_recovery_launches
                VALUES (?, 'prepared', NULL, NULL, NULL)
            """, (expected_digest,))


            return receipt

    def _verify_committed(
        self, conn, plan, serialized, row, owner_context
    ):
        service = self._activation
        baseline = plan.rollback.baseline
        target = baseline.previous_release_id

        if row[0] != serialized:
            raise ReleaseActivationError("Saved plan mismatch")

        expected = ActivationSnapshot(
            target, None, baseline.generation + 1
        )

        if service._snapshot(conn) != expected:
            raise ReleaseActivationError("Recovery state changed")

        history = conn.execute("""
            SELECT rollback_id, failed_release_id,
                   restored_release_id, generation
            FROM release_rollback_history
            WHERE rollback_id = ?
        """, (row[1],)).fetchone()

        if history != (
            row[1],
            baseline.active_release_id,
            target,
            expected.generation,
        ):
            raise ReleaseActivationError("Rollback history mismatch")

        service._verify_release(target, owner_context)
        service._authorize(owner_context)

        return ActivationRollbackReceipt(*history)


    def load_committed(self, expected_digest, *, owner_context):
        service = self._activation
        service._authorize(owner_context)

        with service._transaction() as conn:
            return self._load_committed(
                conn, expected_digest, owner_context
            )

    def _load_committed(self, conn, expected_digest, owner_context):
        service = self._activation
        service._authorize(owner_context)

        if not isinstance(expected_digest, str) or not re.fullmatch(
            r"[a-f0-9]{64}", expected_digest
        ):
            raise ReleaseActivationError("Invalid recovery digest")

        if conn.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' "
            "AND name = 'runtime_recovery_commits'"
        ).fetchone() is None:
            raise ReleaseActivationError("Recovery record missing")

        row = conn.execute(
            "SELECT plan_json, rollback_id "
            "FROM runtime_recovery_commits "
            "WHERE plan_digest = ?",
            (expected_digest,),
        ).fetchone()

        if row is None:
            raise ReleaseActivationError("Recovery record missing")

        try:
            if type(row[0]) is not str or len(row[0]) > 4096:
                raise ValueError("Invalid saved plan")

            raw = json.loads(row[0])

            baseline = ActivationSnapshot(
                **raw["rollback"]["baseline"]
            )

            rollback = ActivationRollbackPlan(
                baseline=baseline,
                suite_digest=raw["rollback"]["suite_digest"],
            )

            plan = RuntimeRecoveryPlan(
                rollback=rollback,
                active_image_digest=raw["active_image_digest"],
                fallback_image_digest=raw["fallback_image_digest"],
            )

            if (
                type(baseline.generation) is not int
                or baseline.generation < 1
                or baseline.active_release_id
                == baseline.previous_release_id
                or rollback.suite_digest != service._suite_digest
            ):
                raise ValueError("Invalid recovery state")

            for value in (
                baseline.active_release_id,
                baseline.previous_release_id,
                plan.active_image_digest,
                plan.fallback_image_digest,
            ):
                if type(value) is not str or not re.fullmatch(
                    r"[a-f0-9]{64}", value
                ):
                    raise ValueError("Invalid saved digest")

            if plan.digest != expected_digest:
                raise ValueError("Recovery digest mismatch")

            serialized = json.dumps(
                asdict(plan),
                sort_keys=True,
                separators=(",", ":"),
            )

        except (ValueError, TypeError, KeyError, RecursionError):
            raise ReleaseActivationError(
                "Saved recovery plan invalid"
            ) from None

        receipt = self._verify_committed(
            conn, plan, serialized, row, owner_context
        )

        return plan, receipt

    def claim_launch(
        self, expected_digest, store, *,
        owner_context, resume=False,
    ):
        from development_manager.execution.runtime_restart_store import (
            RuntimeRestartStore,
        )

        service = self._activation
        service._authorize(owner_context)

        if type(resume) is not bool:
            raise ValueError("Invalid resume mode")

        if store is not None and type(store) is not RuntimeRestartStore:
            raise TypeError("Invalid restart store")

        if resume and store is None:
            raise ReleaseActivationError("Guarded runtime required")

        identity = None
        binding = (None, None, None)

        if store is not None:
            identity = store.identity()

            binding = (
                identity.store_id,
                identity.stop_generation,
                str(store.db_path.resolve(strict=True)),
            )

        with service._transaction(write=True) as conn:
            self._load_committed(
                conn, expected_digest, owner_context
            )

            row = self._launch_record(conn, expected_digest)

            if row == ("prepared", None, None, None):
                if store is not None:
                    budget = store.snapshot()

                    if (
                        budget.pending
                        or budget.locked_out
                        or budget.consecutive_attempts
                        or budget.recent_launches
                        or identity.stop_generation
                    ):
                        raise ReleaseActivationError(
                            "Fresh restart store required"
                        )

                conn.execute(
                    "UPDATE runtime_recovery_launches "
                    "SET state = ?, store_id = ?, "
                    "stop_generation = ?, store_path = ? "
                    "WHERE plan_digest = ?",
                    (
                        "guarded" if store is not None else "legacy",
                        *binding,
                        expected_digest,
                    ),
                )

                return identity

            if resume and row == ("guarded", *binding):
                return identity

            raise ReleaseActivationError(
                "Recovery launch authorization mismatch"
            )

    @staticmethod
    def _launch_record(conn, expected_digest):
        if conn.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' "
            "AND name = 'runtime_recovery_launches'"
        ).fetchone() is None:
            raise ReleaseActivationError("Untracked recovery launch")

        row = conn.execute(
            "SELECT state, store_id, stop_generation, store_path "
            "FROM runtime_recovery_launches WHERE plan_digest = ?",
            (expected_digest,),
        ).fetchone()

        if row is None:
            raise ReleaseActivationError("Untracked recovery launch")

        return row

    def finish_launch(self, expected_digest, *, owner_context):
        service = self._activation
        service._authorize(owner_context)

        with service._transaction(write=True) as conn:
            self._load_committed(
                conn, expected_digest, owner_context
            )

            row = self._launch_record(conn, expected_digest)

            if row[0] == "finished":
                return

            if row[0] not in ("guarded", "legacy"):
                raise ReleaseActivationError("Invalid launch state")

            conn.execute(
                "UPDATE runtime_recovery_launches "
                "SET state = 'finished' WHERE plan_digest = ?",
                (expected_digest,),
            )
