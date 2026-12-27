from __future__ import annotations

import hashlib
import re

from threading import RLock
from uuid import uuid4

from development_manager.execution.change_rollback import (
    RollbackBackend,
    RollbackPlan,
    RollbackFile,
    RollbackReceipt,
)

from development_manager.execution.code_change_proposal import (
    ChangeOperation,
    validate_change_path,
    MAX_FILE_BYTES,
)

from development_manager.execution.controlled_apply import (
    ApplyBackend,
    ApplySnapshot,
    SnapshotFile,
    ApplyTransaction,
    ApplyReceipt,
    ApplyConflict,
)


class MemoryApplyBackend(ApplyBackend, RollbackBackend):
    def __init__(
        self,
        baseline_revision: str,
        files: dict[str, bytes],
    ) -> None:
        if not isinstance(baseline_revision, str) or re.fullmatch(
            r"(?:[a-f0-9]{40}|[a-f0-9]{64})", baseline_revision
        ) is None:
            raise ValueError("Invalid revision")

        if type(files) is not dict:
            raise TypeError("Invalid workspace files")

        self._files = dict(files)
        self._validate_state(self._files)
        self._revision = baseline_revision
        self._journal = {}
        self._rollbacks = {}
        self._lock = RLock()

    @staticmethod
    def _validate_state(files):
        if len(files) > 1000:
            raise ValueError("Workspace file limit exceeded")

        names = set()
        total = 0

        for path, content in files.items():
            validate_change_path(path)

            if type(content) is not bytes or len(content) > MAX_FILE_BYTES:
                raise ValueError("Invalid workspace content")

            key = path.casefold()

            if key in names:
                raise ValueError("Path collision")

            names.add(key)
            total += len(content)

        if total > 16 * 1024 * 1024:
            raise ValueError("Workspace size limit exceeded")

        for key in names:
            parts = key.split("/")

            if any(
                "/".join(parts[:index]) in names
                for index in range(1, len(parts))
            ):
                raise ValueError("File and directory collision")

    def snapshot(self, paths):
        with self._lock:
            for path in paths:
                validate_change_path(path)

            return ApplySnapshot(
                self._revision,
                tuple(
                    SnapshotFile(path, self._files.get(path))
                    for path in paths
                ),
            )

    def commit(self, transaction: ApplyTransaction) -> ApplyReceipt:
        with self._lock:
            if transaction.baseline_revision != self._revision:
                raise ApplyConflict("Workspace revision changed")

            if transaction.transaction_id in self._journal:
                raise ApplyConflict("Transaction already committed")

            if len(self._journal) >= 32:
                raise RuntimeError("Recovery journal limit reached")

            updated = dict(self._files)

            for item in transaction.changes:
                validate_change_path(item.path)

                if updated.get(item.path) != item.before:
                    raise ApplyConflict("Original content changed")

                if item.operation == ChangeOperation.CREATE:
                    if item.before is not None:
                        raise ApplyConflict("Target already exists")

                elif item.operation == ChangeOperation.MODIFY:
                    if item.before is None:
                        raise ApplyConflict("Original file missing")

                else:
                    raise ApplyConflict("Invalid operation")

                updated[item.path] = item.after

            self._validate_state(updated)

            revision = hashlib.sha256(
                (self._revision + transaction.transaction_id).encode("ascii")
            ).hexdigest()

            receipt = ApplyReceipt(
                transaction_id=transaction.transaction_id,
                baseline_revision=self._revision,
                new_revision=revision,
                file_hashes=tuple(
                    (item.path, hashlib.sha256(item.after).hexdigest())
                    for item in transaction.changes
                ),
            )

            self._journal[transaction.transaction_id] = (
                transaction, receipt
            )

            self._files = updated
            self._revision = revision

            return receipt

    def get_rollback_plan(self, transaction_id):
        with self._lock:
            record = self._journal.get(transaction_id)

            if record is None:
                return None

            transaction, receipt = record

            return RollbackPlan(
                transaction_id=transaction_id,
                review_id=transaction.review_id,
                review_digest=transaction.review_digest,
                original_revision=transaction.baseline_revision,
                applied_revision=receipt.new_revision,
                files=tuple(
                    RollbackFile(
                        path=item.path,
                        before_sha256=(
                            hashlib.sha256(item.before).hexdigest()
                            if item.before is not None
                            else None
                        ),
                        after_sha256=hashlib.sha256(item.after).hexdigest(),
                    )
                    for item in transaction.changes
                ),
            )

    def rollback(self, plan):
        with self._lock:
            if type(plan) is not RollbackPlan:
                raise ApplyConflict("Invalid rollback plan")

            expected = self.get_rollback_plan(plan.transaction_id)

            if expected is None or expected != plan:
                raise ApplyConflict("Rollback plan mismatch")

            if plan.transaction_id in self._rollbacks:
                raise ApplyConflict("Transaction already rolled back")

            if self._revision != plan.applied_revision:
                raise ApplyConflict("Workspace revision changed")

            transaction, _ = self._journal[plan.transaction_id]

            updated = dict(self._files)

            for item in transaction.changes:
                if updated.get(item.path) != item.after:
                    raise ApplyConflict("Applied content has changed")

                if item.before is None:
                    del updated[item.path]
                else:
                    updated[item.path] = item.before

            self._validate_state(updated)

            rollback_id = uuid4().hex

            revision = hashlib.sha256(
                (self._revision + rollback_id).encode("ascii")
            ).hexdigest()

            receipt = RollbackReceipt(
                rollback_id=rollback_id,
                transaction_id=plan.transaction_id,
                previous_revision=self._revision,
                new_revision=revision,
                restored_files=tuple(
                    (item.path, item.before_sha256)
                    for item in plan.files
                ),
            )

            self._rollbacks[plan.transaction_id] = receipt
            self._files = updated
            self._revision = revision

            return receipt
