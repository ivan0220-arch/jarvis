from __future__ import annotations

import hashlib
import json

from dataclasses import dataclass, asdict
from enum import StrEnum
from uuid import uuid4

from development_manager.execution.release_activation import (
    ReleaseActivationService,
    ActivationPlan,
    ActivationReceipt,
    ReleaseActivationError,
)

from development_manager.execution.release_health import (
    ReleaseHealthCheck,
    ReleaseHealthReport,
)


class TrialState(StrEnum):
    ACTIVATED = "activated"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class TrialPlan:
    activation: ActivationPlan

    @property
    def digest(self):
        return hashlib.sha256(
            json.dumps(
                {
                    "operation": "trial_activation",
                    "plan": asdict(self),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class TrialResult:
    trial_id: str
    state: TrialState
    health: ReleaseHealthReport
    activation: ActivationReceipt | None = None


class ReleaseTrialService:
    def __init__(self, activation, health):
        if type(activation) is not ReleaseActivationService:
            raise TypeError("Invalid activation service")

        if type(health) is not ReleaseHealthCheck:
            raise TypeError("Invalid health service")

        self._activation = activation
        self._health = health

        with activation._transaction(write=True) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS release_trials (
                    trial_id TEXT PRIMARY KEY NOT NULL,
                    release_id TEXT NOT NULL,
                    plan_digest TEXT NOT NULL,
                    state TEXT NOT NULL
                )
            """)

    def prepare(self, release_id, *, owner_context):
        return TrialPlan(
            self._activation.prepare(
                release_id,
                owner_context=owner_context,
            )
        )


    def _begin(self, plan, owner_context):
        service = self._activation
        service._authorize(owner_context)

        with service._transaction(write=True) as conn:
            current = service._snapshot(conn)

            if current != plan.activation.baseline:
                raise ReleaseActivationError("Activation state changed")

            if plan.activation.suite_digest != service._suite_digest:
                raise ReleaseActivationError("Test suite changed")

            service._verify_release(
                plan.activation.release_id,
                owner_context,
            )

            if conn.execute("""
                SELECT 1 FROM release_trials
                WHERE state = 'pending'
            """).fetchone():
                raise ReleaseActivationError("Trial already pending")

            trial_id = uuid4().hex

            conn.execute("""
                INSERT INTO release_trials
                VALUES (?, ?, ?, 'pending')
            """, (
                trial_id,
                plan.activation.release_id,
                plan.digest,
            ))

            return trial_id

    def _abort(self, trial_id):
        with self._activation._transaction(write=True) as conn:
            conn.execute("""
                UPDATE release_trials
                SET state = 'aborted'
                WHERE trial_id = ? AND state = 'pending'
            """, (trial_id,))

    async def run(self, plan, expected_digest, *, owner_context):
        if type(plan) is not TrialPlan or plan.digest != expected_digest:
            raise ReleaseActivationError("Trial approval mismatch")

        trial_id = self._begin(plan, owner_context)

        try:
            health = await self._health.check(
                plan.activation.release_id,
                owner_context=owner_context,
            )

            if (
                type(health) is not ReleaseHealthReport
                or health.release_id != plan.activation.release_id
            ):
                raise ReleaseActivationError("Invalid health report")

            if not health.healthy:
                return TrialResult(
                    trial_id,
                    TrialState.REJECTED,
                    health,
                )

            if (
                health.testing is None
                or health.testing.suite_digest
                != plan.activation.suite_digest
            ):
                raise ReleaseActivationError("Health suite mismatch")

            receipt = self._publish(
                trial_id, plan, owner_context
            )

            return TrialResult(
                trial_id,
                TrialState.ACTIVATED,
                health,
                receipt,
            )

        finally:
            self._abort(trial_id)


    def _publish(self, trial_id, plan, owner_context):
        service = self._activation

        with service._transaction(write=True) as conn:
            row = conn.execute("""
                SELECT release_id, plan_digest, state
                FROM release_trials WHERE trial_id = ?
            """, (trial_id,)).fetchone()

            if row != (
                plan.activation.release_id,
                plan.digest,
                "pending",
            ):
                raise ReleaseActivationError("Trial state changed")

            current = service._snapshot(conn)

            if current != plan.activation.baseline:
                raise ReleaseActivationError("Activation state changed")

            service._verify_release(
                plan.activation.release_id,
                owner_context,
            )

            service._authorize(owner_context)

            activation_id = uuid4().hex
            generation = current.generation + 1
            release_id = plan.activation.release_id

            conn.execute("""
                INSERT INTO activation_history
                VALUES (?, ?, ?, ?)
            """, (
                activation_id, release_id,
                current.active_release_id, generation,
            ))

            conn.execute("""
                UPDATE activation_state
                SET active_release_id = ?,
                    previous_release_id = ?,
                    generation = ?
                WHERE id = 1
            """, (
                release_id,
                current.active_release_id,
                generation,
            ))

            conn.execute("""
                UPDATE release_trials
                SET state = 'committed'
                WHERE trial_id = ?
            """, (trial_id,))

            return ActivationReceipt(
                activation_id=activation_id,
                release_id=release_id,
                previous_release_id=current.active_release_id,
                generation=generation,
            )

    def recover_pending(self, *, owner_context):
        self._activation._authorize(owner_context)

        with self._activation._transaction(write=True) as conn:
            result = conn.execute("""
                UPDATE release_trials
                SET state = 'aborted'
                WHERE state = 'pending'
            """)

            return result.rowcount
