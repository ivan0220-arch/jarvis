from __future__ import annotations

import tempfile

from dataclasses import dataclass
from pathlib import Path

from development_manager.execution.release_activation import (
    ReleaseActivationService,
    ActivationRollbackPlan,
    ActivationRollbackReceipt,
)
from development_manager.execution.runtime_release_builder import (
    RuntimeReleaseBuilder,
    digest_of,
)
from development_manager.execution.runtime_supervisor import (
    RuntimeSupervisor,
    RuntimeSnapshot,
    RuntimeState,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)


class RuntimeRecoveryError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class RuntimeRecoveryPlan:
    rollback: ActivationRollbackPlan
    active_image_digest: str
    fallback_image_digest: str

    @property
    def digest(self):
        return digest_of({
            "operation": "runtime_recovery",
            "rollback": self.rollback.digest,
            "active": self.active_image_digest,
            "fallback": self.fallback_image_digest,
        })


@dataclass(frozen=True, slots=True)
class RuntimeRecoveryResult:
    initial: RuntimeSnapshot
    restored: RuntimeSnapshot | None = None
    rollback: ActivationRollbackReceipt | None = None


@dataclass(frozen=True, slots=True)
class RuntimeResumeResult:
    restored: RuntimeSnapshot
    rollback: ActivationRollbackReceipt


class RuntimeRecoveryCoordinator:
    def __init__(
        self, activation, baseline, runtime_root,
        supervisor_factory, instance_lock,
    ):
        if type(activation) is not ReleaseActivationService:
            raise TypeError("Invalid activation service")

        if type(instance_lock) is not RuntimeInstanceLock:
            raise TypeError("Invalid runtime lock")

        if not callable(supervisor_factory):
            raise TypeError("Invalid supervisor factory")

        self._activation = activation
        self._builder = RuntimeReleaseBuilder()
        self._baseline = dict(baseline)
        self._root = Path(runtime_root).resolve(strict=True)
        self._factory = supervisor_factory
        self._lock = instance_lock
        self._current = None
        self._stop = False
        self._used = False

        if not self._root.is_dir():
            raise ValueError("Invalid runtime root")

    def _images(self, rollback, owner_context):
        active = self._activation.resolve_active(
            owner_context=owner_context
        )

        if active.snapshot != rollback.baseline:
            raise RuntimeRecoveryError("Activation state changed")

        fallback = self._activation.resolve_rollback_target(
            rollback, owner_context=owner_context
        )

        return (
            self._builder.build(self._baseline, active),
            self._builder.build(self._baseline, fallback),
        )

    def prepare(self, *, owner_context):
        rollback = self._activation.prepare_rollback(
            owner_context=owner_context
        )

        active, fallback = self._images(
            rollback, owner_context
        )

        return RuntimeRecoveryPlan(
            rollback=rollback,
            active_image_digest=active.digest,
            fallback_image_digest=fallback.digest,
        )

    def request_stop(self):
        self._stop = True

        if self._current is not None:
            self._current.request_stop()

    async def _launch(
        self, directory, *,
        recovery_digest=None,
        owner_context=None,
        resume=False,
    ):
        supervisor = self._factory(directory)

        if type(supervisor) is not RuntimeSupervisor:
            raise RuntimeRecoveryError("Invalid runtime supervisor")

        journal = None
        store = supervisor.guarded_restart_store

        if recovery_digest is not None:
            from development_manager.execution.runtime_recovery_journal import (
                RuntimeRecoveryJournal,
            )

            journal = RuntimeRecoveryJournal(self._activation)

            identity = journal.claim_launch(
                recovery_digest,
                store,
                owner_context=owner_context,
                resume=resume,
            )

            if identity is not None:
                supervisor.bind_restart_identity(identity)

        self._current = supervisor

        if self._stop:
            supervisor.request_stop()

        result = await supervisor.run()

        if (
            journal is not None
            and result.pid is None
            and result.state in (
                RuntimeState.STOPPED,
                RuntimeState.LOCKED_OUT,
            )
            and (store is None or not store.snapshot().pending)
        ):
            journal.finish_launch(
                recovery_digest,
                owner_context=owner_context,
            )

        return result

    async def run(self, plan, expected_digest, *, owner_context):
        if self._used or self._stop:
            raise RuntimeRecoveryError("Recovery coordinator unavailable")

        if (
            type(plan) is not RuntimeRecoveryPlan
            or plan.digest != expected_digest
        ):
            raise RuntimeRecoveryError("Recovery approval mismatch")

        self._used = True
        self._lock.acquire()

        try:
            return await self._run(plan, owner_context)

        finally:
            if (
                self._current is None
                or self._current.snapshot().pid is None
            ):
                self._lock.release()

    async def resume(self, expected_digest, *, owner_context):
        from development_manager.execution.runtime_recovery_journal import (
            RuntimeRecoveryJournal,
        )

        if self._used or self._stop:
            raise RuntimeRecoveryError("Recovery coordinator unavailable")

        self._used = True
        self._lock.acquire()

        try:
            journal = RuntimeRecoveryJournal(self._activation)

            plan, receipt = journal.load_committed(
                expected_digest,
                owner_context=owner_context,
            )

            active = self._activation.resolve_active(
                owner_context=owner_context,
            )

            if (
                active.snapshot.active_release_id
                != receipt.restored_release_id
                or active.snapshot.previous_release_id is not None
                or active.snapshot.generation != receipt.generation
            ):
                raise RuntimeRecoveryError("Restored activation changed")

            image = self._builder.build(self._baseline, active)

            if image.digest != plan.fallback_image_digest:
                raise RuntimeRecoveryError("Restored image changed")

            directory = Path(tempfile.mkdtemp(
                prefix="jarvis-resume-",
                dir=self._root,
            ))

            fallback_root = self._builder.materialize(
                image,
                plan.fallback_image_digest,
                directory / "fallback",
            )

            if self._activation.snapshot(
                owner_context=owner_context,
            ) != active.snapshot:
                raise RuntimeRecoveryError("Activation state changed")

            result = await self._launch(
                fallback_root,
                recovery_digest=expected_digest,
                owner_context=owner_context,
                resume=True,
            )

            return RuntimeResumeResult(
                restored=result,
                rollback=receipt,
            )

        finally:
            if (
                self._current is None
                or self._current.snapshot().pid is None
            ):
                self._lock.release()

    async def _run(self, plan, owner_context):
        active, fallback = self._images(
            plan.rollback, owner_context
        )

        if (
            active.digest != plan.active_image_digest
            or fallback.digest != plan.fallback_image_digest
        ):
            raise RuntimeRecoveryError("Runtime image changed")

        directory = Path(tempfile.mkdtemp(
            prefix="jarvis-runtime-",
            dir=self._root,
        ))

        active_root = self._builder.materialize(
            active, plan.active_image_digest,
            directory / "active",
        )

        if self._activation.snapshot(
            owner_context=owner_context
        ) != plan.rollback.baseline:
            raise RuntimeRecoveryError("Activation state changed")

        initial = await self._launch(active_root)

        if (
            self._stop
            or initial.state != RuntimeState.LOCKED_OUT
            or initial.pid is not None
        ):
            return RuntimeRecoveryResult(initial=initial)

        target = self._activation.resolve_rollback_target(
            plan.rollback,
            owner_context=owner_context,
        )

        fallback = self._builder.build(
            self._baseline, target
        )

        fallback_root = self._builder.materialize(
            fallback,
            plan.fallback_image_digest,
            directory / "fallback",
        )

        from development_manager.execution.runtime_recovery_journal import (
            RuntimeRecoveryJournal,
        )

        receipt = RuntimeRecoveryJournal(self._activation).commit(
            plan,
            plan.digest,
            owner_context=owner_context,
        )

        restored = self._activation.resolve_active(
            owner_context=owner_context
        )

        if restored.snapshot != target.snapshot:
            raise RuntimeRecoveryError("Restored activation mismatch")

        if self._builder.build(
            self._baseline, restored
        ).digest != plan.fallback_image_digest:
            raise RuntimeRecoveryError("Restored image mismatch")

        result = await self._launch(
            fallback_root,
            recovery_digest=plan.digest,
            owner_context=owner_context,
        )

        return RuntimeRecoveryResult(
            initial=initial,
            restored=result,
            rollback=receipt,
        )
