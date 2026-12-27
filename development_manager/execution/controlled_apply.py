from __future__ import annotations

import hashlib
import re

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import uuid4

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ChangeOperation,
)

from development_manager.execution.patch_builder import (
    PatchBuilder,
    PatchBuilderError,
)

from development_manager.execution.code_security_review import (
    CodeSecurityReviewer,
    SecurityReviewState,
)

from development_manager.execution.change_owner_approval import (
    ChangeOwnerApproval,
    ChangeApprovalPermit,
)


class ApplyState(StrEnum):
    APPLIED = "applied"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"
    CONFLICT = "conflict"
    ERROR = "error"


class ApplyConflict(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class SnapshotFile:
    path: str
    content: bytes | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class ApplySnapshot:
    baseline_revision: str
    files: tuple[SnapshotFile, ...]


@dataclass(frozen=True, slots=True)
class ApplyFile:
    path: str
    operation: ChangeOperation
    before: bytes | None = field(repr=False)
    after: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class ApplyTransaction:
    transaction_id: str
    review_id: str
    review_digest: str
    proposal_digest: str
    patch_digest: str
    baseline_revision: str
    changes: tuple[ApplyFile, ...]


@dataclass(frozen=True, slots=True)
class ApplyReceipt:
    transaction_id: str
    baseline_revision: str
    new_revision: str
    file_hashes: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class ApplyResult:
    state: ApplyState
    transaction_id: str | None = None
    receipt: ApplyReceipt | None = None

    @property
    def successful(self) -> bool:
        return self.state == ApplyState.APPLIED


class ApplyBackend(ABC):
    @abstractmethod
    def snapshot(self, paths: tuple[str, ...]) -> ApplySnapshot:
        ...

    @abstractmethod
    def commit(self, transaction: ApplyTransaction) -> ApplyReceipt:
        ...


class ControlledApplyService:
    def __init__(
        self,
        approval: ChangeOwnerApproval,
        backend: ApplyBackend | None = None,
    ) -> None:
        if type(approval) is not ChangeOwnerApproval:
            raise TypeError("Invalid owner approval service")

        if backend is not None and not isinstance(backend, ApplyBackend):
            raise TypeError("Invalid apply backend")

        self._approval = approval
        self._backend = backend
        self._builder = PatchBuilder()
        self._security = CodeSecurityReviewer()

    @staticmethod
    def _valid_receipt(receipt, transaction):
        return (
            type(receipt) is ApplyReceipt
            and receipt.transaction_id == transaction.transaction_id
            and receipt.baseline_revision == transaction.baseline_revision
            and isinstance(receipt.new_revision, str)
            and re.fullmatch(
                r"(?:[a-f0-9]{40}|[a-f0-9]{64})",
                receipt.new_revision,
            ) is not None
            and receipt.new_revision != transaction.baseline_revision
            and receipt.file_hashes == tuple(
                (item.path, hashlib.sha256(item.after).hexdigest())
                for item in transaction.changes
            )
        )

    def apply(
        self,
        proposal: CodeChangeProposal,
        permit: ChangeApprovalPermit,
    ) -> ApplyResult:

        if (
            type(proposal) is not CodeChangeProposal
            or type(permit) is not ChangeApprovalPermit
            or proposal.digest != permit.proposal_digest
        ):
            return ApplyResult(ApplyState.BLOCKED)

        if self._backend is None:
            return ApplyResult(ApplyState.UNAVAILABLE)

        try:
            paths = tuple(item.path for item in proposal.changes)
            snapshot = self._backend.snapshot(paths)

            if type(snapshot) is not ApplySnapshot:
                return ApplyResult(ApplyState.ERROR)

            if snapshot.baseline_revision != permit.baseline_revision:
                return ApplyResult(ApplyState.CONFLICT)

            if (
                len(snapshot.files) != len(paths)
                or any(type(item) is not SnapshotFile for item in snapshot.files)
            ):
                return ApplyResult(ApplyState.ERROR)

            originals = {
                item.path: item.content for item in snapshot.files
            }

            patch = self._builder.build(proposal, originals)

            if patch.digest != permit.patch_digest:
                return ApplyResult(ApplyState.BLOCKED)

            security = self._security.review(
                proposal, originals, patch
            )

            if security.state == SecurityReviewState.BLOCKED:
                return ApplyResult(ApplyState.BLOCKED)

            transaction = ApplyTransaction(
                transaction_id=uuid4().hex,
                review_id=permit.review_id,
                review_digest=permit.review_digest,
                proposal_digest=proposal.digest,
                patch_digest=patch.digest,
                baseline_revision=snapshot.baseline_revision,
                changes=tuple(
                    ApplyFile(
                        item.path,
                        item.operation,
                        originals[item.path],
                        item.content.encode("utf-8"),
                    )
                    for item in proposal.changes
                ),
            )

        except (PatchBuilderError, ApplyConflict):
            return ApplyResult(ApplyState.CONFLICT)

        except Exception:
            return ApplyResult(ApplyState.ERROR)

        return self._commit(transaction, permit)

    def _commit(self, transaction, permit):
        try:
            allowed = self._approval.consume(
                permit,
                baseline_revision=transaction.baseline_revision,
                proposal_digest=transaction.proposal_digest,
                patch_digest=transaction.patch_digest,
            )

        except Exception:
            return ApplyResult(ApplyState.BLOCKED)

        if not allowed:
            return ApplyResult(ApplyState.BLOCKED)

        try:
            receipt = self._backend.commit(transaction)

            if not self._valid_receipt(receipt, transaction):
                return ApplyResult(
                    ApplyState.ERROR, transaction.transaction_id
                )

            return ApplyResult(
                ApplyState.APPLIED,
                transaction.transaction_id,
                receipt,
            )

        except ApplyConflict:
            return ApplyResult(
                ApplyState.CONFLICT, transaction.transaction_id
            )

        except Exception:
            return ApplyResult(
                ApplyState.ERROR, transaction.transaction_id
            )
