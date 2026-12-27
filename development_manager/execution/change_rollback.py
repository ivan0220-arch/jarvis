from __future__ import annotations

import hashlib
import json
import re

from abc import ABC, abstractmethod
from dataclasses import dataclass, asdict
from enum import StrEnum

from development_manager.execution.controlled_apply import ApplyConflict


class RollbackState(StrEnum):
    ROLLED_BACK = "rolled_back"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class RollbackFile:
    path: str
    before_sha256: str | None
    after_sha256: str


@dataclass(frozen=True, slots=True)
class RollbackPlan:
    transaction_id: str
    review_id: str
    review_digest: str
    original_revision: str
    applied_revision: str
    files: tuple[RollbackFile, ...]

    @property
    def digest(self) -> str:
        return hashlib.sha256(
            json.dumps(
                asdict(self),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class RollbackReceipt:
    rollback_id: str
    transaction_id: str
    previous_revision: str
    new_revision: str
    restored_files: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True, slots=True)
class RollbackResult:
    state: RollbackState
    receipt: RollbackReceipt | None = None

    @property
    def successful(self) -> bool:
        return self.state == RollbackState.ROLLED_BACK


class RollbackBackend(ABC):
    @abstractmethod
    def get_rollback_plan(
        self, transaction_id: str
    ) -> RollbackPlan | None:
        ...

    @abstractmethod
    def rollback(self, plan: RollbackPlan) -> RollbackReceipt:
        ...


class ControlledRollbackService:
    def __init__(
        self,
        backend: RollbackBackend | None = None,
        *,
        owner_authorizer=None,
    ) -> None:
        if backend is not None and not isinstance(backend, RollbackBackend):
            raise TypeError("Invalid rollback backend")

        if owner_authorizer is not None and not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        self._backend = backend
        self._owner_authorizer = owner_authorizer

    def _authorized(self, context) -> bool:
        try:
            return (
                self._owner_authorizer is not None
                and self._owner_authorizer(context) is True
            )
        except Exception:
            return False

    @staticmethod
    def _valid_id(transaction_id):
        return (
            isinstance(transaction_id, str)
            and re.fullmatch(r"[a-f0-9]{32}", transaction_id) is not None
        )

    def inspect(self, transaction_id, *, owner_context):
        if (
            not self._authorized(owner_context)
            or not self._valid_id(transaction_id)
            or self._backend is None
        ):
            return None

        try:
            plan = self._backend.get_rollback_plan(transaction_id)

            if type(plan) is RollbackPlan and plan.transaction_id == transaction_id:
                return plan

        except Exception:
            pass

        return None

    def rollback(
        self,
        transaction_id: str,
        expected_digest: str,
        *,
        owner_context,
    ) -> RollbackResult:

        if (
            not self._authorized(owner_context)
            or not self._valid_id(transaction_id)
        ):
            return RollbackResult(RollbackState.BLOCKED)

        if self._backend is None:
            return RollbackResult(RollbackState.UNAVAILABLE)

        try:
            plan = self._backend.get_rollback_plan(transaction_id)

            if plan is None:
                return RollbackResult(RollbackState.NOT_FOUND)

            if (
                type(plan) is not RollbackPlan
                or plan.transaction_id != transaction_id
                or plan.digest != expected_digest
            ):
                return RollbackResult(RollbackState.BLOCKED)

            receipt = self._backend.rollback(plan)

            if (
                type(receipt) is not RollbackReceipt
                or receipt.transaction_id != transaction_id
                or receipt.previous_revision != plan.applied_revision
                or not self._valid_id(receipt.rollback_id)
                or not isinstance(receipt.new_revision, str)
                or re.fullmatch(
                    r"(?:[a-f0-9]{40}|[a-f0-9]{64})",
                    receipt.new_revision,
                ) is None
                or receipt.new_revision in (
                    plan.original_revision, plan.applied_revision
                )
                or receipt.restored_files != tuple(
                    (item.path, item.before_sha256)
                    for item in plan.files
                )
            ):
                return RollbackResult(RollbackState.ERROR)

            return RollbackResult(
                RollbackState.ROLLED_BACK, receipt
            )

        except ApplyConflict:
            return RollbackResult(RollbackState.CONFLICT)

        except Exception:
            return RollbackResult(RollbackState.ERROR)
