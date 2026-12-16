from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4


class ApprovalDecision(str, Enum):
    GRANTED = "granted"
    REJECTED = "rejected"
    PENDING = "pending"


@dataclass(slots=True)
class ApprovalRequest:
    request_id: str
    reason: str
    step_id: str = ""
    decision: ApprovalDecision = ApprovalDecision.PENDING
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    resolved_at: datetime | None = None


class ApprovalSystem:
    """Механизм подтверждения критических операций.

    Режимы:
    - DM_AUTO_APPROVE=1 → все запросы одобряются автоматически;
    - иначе → ждём grant()/reject() или таймаут (→ REJECTED).
    """

    def __init__(
        self,
        default_timeout: float = 300.0,
        logger: logging.Logger | None = None,
        feedback_store=None,
    ) -> None:
        if default_timeout <= 0:
            raise ValueError(
                "default_timeout must be greater than zero"
            )

        self._default_timeout = default_timeout
        self._auto_approve = os.getenv(
            "DM_AUTO_APPROVE", "0"
        ) == "1"
        self._requests: dict[str, ApprovalRequest] = {}
        self._events: dict[str, asyncio.Event] = {}
        self._feedback_store = feedback_store
        self._logger = logger or logging.getLogger(
            "development_manager.approval_system"
        )

    @property
    def auto_approve(self) -> bool:
        return self._auto_approve

    async def request(
        self,
        reason: str,
        step_id: str = "",
        timeout: float | None = None,
    ) -> ApprovalDecision:
        request_id = str(uuid4())
        req = ApprovalRequest(
            request_id=request_id,
            reason=reason,
            step_id=step_id,
        )
        self._requests[request_id] = req
        self._events[request_id] = asyncio.Event()

        if self._auto_approve:
            self._resolve(request_id, ApprovalDecision.GRANTED)
            self._logger.info(
                "Auto-approved: %s (step=%s)",
                reason,
                step_id,
            )
            return req.decision

        effective_timeout = (
            timeout if timeout is not None else self._default_timeout
        )

        self._logger.warning(
            "Approval required: %s (step=%s, request_id=%s, timeout=%.1fs)",
            reason,
            step_id,
            request_id,
            effective_timeout,
        )

        try:
            await asyncio.wait_for(
                self._events[request_id].wait(),
                timeout=effective_timeout,
            )
        except asyncio.TimeoutError:
            self._resolve(
                request_id, ApprovalDecision.REJECTED
            )
            self._logger.warning(
                "Approval timed out: %s (request_id=%s)",
                reason,
                request_id,
            )

        return req.decision

    def grant(self, request_id: str) -> None:
        self._resolve(request_id, ApprovalDecision.GRANTED)

    def reject(self, request_id: str) -> None:
        self._resolve(request_id, ApprovalDecision.REJECTED)

    def get(self, request_id: str) -> ApprovalRequest | None:
        return self._requests.get(request_id)

    def list_pending(self) -> list[ApprovalRequest]:
        return [
            r for r in self._requests.values()
            if r.decision == ApprovalDecision.PENDING
        ]

    def _resolve(
        self,
        request_id: str,
        decision: ApprovalDecision,
    ) -> None:
        req = self._requests.get(request_id)
        if req is None:
            return

        if req.decision != ApprovalDecision.PENDING:
            return  # уже решено

        req.decision = decision
        req.resolved_at = datetime.now(timezone.utc)

        if (
            self._feedback_store is not None
            and req.step_id
        ):
            try:
                self._feedback_store.add(
                    task_id=req.step_id,
                    is_correct=(
                        decision == ApprovalDecision.GRANTED
                    ),
                    comment=f"approval: {req.reason[:120]}",
                    source="approval",
                )
            except Exception:
                self._logger.exception(
                    "Failed to record approval feedback"
                )

        event = self._events.get(request_id)
        if event:
            event.set()