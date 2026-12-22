from __future__ import annotations

import asyncio
import logging
import math
from time import monotonic as _monotonic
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
        auto_approve: bool | None = None,
    ) -> None:
        self._default_timeout = self._validate_timeout(default_timeout)
        if auto_approve is not None and not isinstance(auto_approve, bool):
            raise ValueError("auto_approve must be a boolean or None")

        self._auto_approve = (
            os.getenv("DM_AUTO_APPROVE", "0") == "1"
            if auto_approve is None
            else auto_approve
        )
        self._requests: dict[str, ApprovalRequest] = {}
        self._events: dict[str, asyncio.Event] = {}
        self._deadlines: dict[str, float] = {}
        self._feedback_store = feedback_store
        self._logger = logger or logging.getLogger(
            "development_manager.approval_system"
        )

    @property
    def auto_approve(self) -> bool:
        return self._auto_approve

    @staticmethod
    def _validate_timeout(timeout: float) -> float:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise ValueError("Timeout must be a positive finite number")

        try:
            value = float(timeout)
        except (OverflowError, ValueError):
            raise ValueError("Invalid timeout") from None

        if not math.isfinite(value) or value <= 0:
            raise ValueError("Timeout must be a positive finite number")

        return value

    async def request(
        self,
        reason: str,
        step_id: str = "",
        timeout: float | None = None,
    ) -> ApprovalDecision:
        effective_timeout = self._validate_timeout(
            timeout if timeout is not None else self._default_timeout
        )

        request_id = str(uuid4())

        req = ApprovalRequest(
            request_id=request_id,
            reason=reason,
            step_id=step_id,
        )

        event = asyncio.Event()
        deadline = _monotonic() + effective_timeout

        self._requests[request_id] = req
        self._events[request_id] = event
        self._deadlines[request_id] = deadline

        try:
            if self._auto_approve:
                self._resolve(request_id, ApprovalDecision.GRANTED)

                self._logger.info(
                    "Automatic approval decision: %s",
                    req.decision.value,
                )

                return req.decision

            self._logger.warning(
                "Approval required: step=%s request_id=%s timeout=%.1fs",
                step_id,
                request_id,
                effective_timeout,
            )

            try:
                await asyncio.wait_for(
                    event.wait(),
                    timeout=max(0.0, deadline - _monotonic()),
                )

            except asyncio.TimeoutError:
                self._resolve(request_id, ApprovalDecision.REJECTED)

                self._logger.warning(
                    "Approval timed out: request_id=%s",
                    request_id,
                )

            return req.decision

        except asyncio.CancelledError:
            self._resolve(request_id, ApprovalDecision.REJECTED)
            raise

        except Exception:
            self._resolve(request_id, ApprovalDecision.REJECTED)
            raise

        finally:
            self._events.pop(request_id, None)
            self._deadlines.pop(request_id, None)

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

        deadline = self._deadlines.get(request_id)

        if (
            decision == ApprovalDecision.GRANTED
            and deadline is not None
            and _monotonic() >= deadline
        ):
            decision = ApprovalDecision.REJECTED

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