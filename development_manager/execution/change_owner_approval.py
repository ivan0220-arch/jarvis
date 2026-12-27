from __future__ import annotations

import asyncio
import math

from dataclasses import dataclass, field
from threading import RLock
from time import monotonic
from uuid import uuid4

from development_manager.security.approval_system import (
    ApprovalSystem,
    ApprovalDecision,
)

from development_manager.execution.change_review import (
    ChangeReviewService,
    ChangeReviewReport,
)


class ChangeApprovalError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class PendingChangeApproval:
    request_id: str
    review_id: str
    review_digest: str


@dataclass(frozen=True, slots=True)
class ChangeApprovalPermit:
    permit_id: str = field(repr=False)
    review_id: str
    review_digest: str
    proposal_digest: str
    patch_digest: str
    baseline_revision: str
    issued_at: float
    expires_at: float


@dataclass(slots=True)
class _PendingApproval:
    report: ChangeReviewReport
    approvals: ApprovalSystem
    loop: asyncio.AbstractEventLoop


class ChangeOwnerApproval:
    def __init__(
        self,
        reviews: ChangeReviewService,
        *,
        owner_authorizer=None,
        timeout: float = 120.0,
        permit_ttl: float = 300.0,
        clock=monotonic,
    ) -> None:
        if type(reviews) is not ChangeReviewService:
            raise TypeError("Invalid change review service")

        for value in (timeout, permit_ttl):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0.01 <= value <= 900
            ):
                raise ValueError("Invalid approval time limit")

        if owner_authorizer is not None and not callable(owner_authorizer):
            raise TypeError("Invalid owner authorizer")

        if not callable(clock):
            raise TypeError("Invalid clock")

        self._reviews = reviews
        self._owner_authorizer = owner_authorizer
        self._timeout = float(timeout)
        self._permit_ttl = float(permit_ttl)
        self._clock = clock

        self._pending = {}
        self._permits = {}
        self._attempted = set()
        self._lock = RLock()

    def _now(self) -> float:
        try:
            value = float(self._clock())

            if not math.isfinite(value):
                raise ValueError

            return value

        except Exception:
            raise ChangeApprovalError("Invalid approval clock") from None

    def _current(self, report) -> bool:
        return (
            self._reviews.get(report.review_id) is report
            and report.ready_for_owner
        )

    def _prune(self) -> None:
        now = self._now()

        for review_id, permit in tuple(self._permits.items()):
            if (
                not permit.issued_at <= now < permit.expires_at
                or self._reviews.get(review_id) is None
            ):
                self._permits.pop(review_id, None)

        self._attempted = {
            review_id for review_id in self._attempted
            if review_id in self._pending
            or self._reviews.get(review_id) is not None
        }

    def list_pending(self) -> tuple[PendingChangeApproval, ...]:
        with self._lock:
            return tuple(
                PendingChangeApproval(
                    request_id=request.request_id,
                    review_id=review_id,
                    review_digest=pending.report.digest,
                )
                for review_id, pending in self._pending.items()
                for request in pending.approvals.list_pending()
            )

    async def request_approval(
        self,
        review_id: str,
        expected_digest: str,
    ) -> ChangeApprovalPermit | None:

        if self._owner_authorizer is None:
            return None

        if not isinstance(review_id, str):
            return None

        with self._lock:
            self._prune()
            report = self._reviews.get(review_id)

            if (
                report is None
                or not self._current(report)
                or report.digest != expected_digest
                or review_id in self._attempted
                or len(self._pending) >= 32
            ):
                return None

            approvals = ApprovalSystem(
                default_timeout=self._timeout,
                auto_approve=False,
            )

            pending = _PendingApproval(
                report,
                approvals,
                asyncio.get_running_loop(),
            )

            self._pending[review_id] = pending
            self._attempted.add(review_id)

        try:
            decision = await approvals.request(
                reason=f"Code change review SHA256: {expected_digest}",
                step_id=review_id,
            )

            with self._lock:
                if (
                    decision is not ApprovalDecision.GRANTED
                    or not self._current(report)
                    or report.digest != expected_digest
                ):
                    return None

                now = self._now()
                validation = report.security.validation

                permit = ChangeApprovalPermit(
                    permit_id=uuid4().hex,
                    review_id=review_id,
                    review_digest=report.digest,
                    proposal_digest=validation.proposal_digest,
                    patch_digest=validation.patch_digest,
                    baseline_revision=report.baseline_revision,
                    issued_at=now,
                    expires_at=now + self._permit_ttl,
                )

                self._permits[review_id] = permit
                return permit

        finally:
            with self._lock:
                self._pending.pop(review_id, None)

    def decide(
        self,
        review_id: str,
        request_id: str,
        review_digest: str,
        *,
        owner_context,
        grant: bool,
    ) -> bool:

        if (
            self._owner_authorizer is None
            or type(grant) is not bool
            or not isinstance(review_id, str)
            or not isinstance(request_id, str)
        ):
            return False

        try:
            if self._owner_authorizer(owner_context) is not True:
                return False

            loop = asyncio.get_running_loop()

        except Exception:
            return False

        with self._lock:
            pending = self._pending.get(review_id)

            if (
                pending is None
                or pending.loop is not loop
                or not self._current(pending.report)
                or pending.report.digest != review_digest
            ):
                return False

            request = pending.approvals.get(request_id)

            if (
                request is None
                or request.decision is not ApprovalDecision.PENDING
            ):
                return False

            if grant:
                pending.approvals.grant(request_id)
                return request.decision is ApprovalDecision.GRANTED

            pending.approvals.reject(request_id)
            return request.decision is ApprovalDecision.REJECTED

    def consume(
        self,
        permit: ChangeApprovalPermit,
        *,
        baseline_revision: str,
        proposal_digest: str,
        patch_digest: str,
    ) -> bool:

        if type(permit) is not ChangeApprovalPermit:
            return False

        with self._lock:
            self._prune()

            saved = self._permits.get(permit.review_id)

            if saved is None or saved != permit:
                return False

            report = self._reviews.get(permit.review_id)

            if (
                report is None
                or not report.ready_for_owner
                or report.digest != permit.review_digest
                or permit.baseline_revision != baseline_revision
                or permit.proposal_digest != proposal_digest
                or permit.patch_digest != patch_digest
                or not permit.issued_at <= self._now() < permit.expires_at
            ):
                return False

            del self._permits[permit.review_id]

            return True
