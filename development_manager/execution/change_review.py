from __future__ import annotations

import hashlib
import json
import re

from collections import OrderedDict
from dataclasses import dataclass, asdict
from enum import StrEnum
from threading import RLock
from uuid import uuid4

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ChangeOperation,
)

from development_manager.execution.patch_builder import PatchSet

from development_manager.execution.code_security_review import (
    CodeSecurityReviewer,
    SecurityReviewReport,
    SecurityReviewState,
)

from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
    AutomaticTestReport,
    TestRunState,
)


class ChangeReviewState(StrEnum):
    BLOCKED = "blocked"
    TESTING_UNAVAILABLE = "testing_unavailable"
    TEST_FAILED = "test_failed"
    READY_FOR_OWNER = "ready_for_owner"


@dataclass(frozen=True, slots=True)
class ReviewFile:
    path: str
    operation: ChangeOperation
    before_sha256: str | None
    after_sha256: str
    added_lines: int
    removed_lines: int


@dataclass(frozen=True, slots=True)
class ChangeReviewReport:
    review_id: str
    baseline_revision: str | None
    security: SecurityReviewReport
    testing: AutomaticTestReport | None
    files: tuple[ReviewFile, ...]

    @property
    def state(self) -> ChangeReviewState:
        if (
            self.baseline_revision is None
            or self.security.state == SecurityReviewState.BLOCKED
            or self.testing is None
        ):
            return ChangeReviewState.BLOCKED

        validation = self.security.validation

        if (
            self.testing.baseline_revision != self.baseline_revision
            or self.testing.proposal_digest != validation.proposal_digest
            or self.testing.patch_digest != validation.patch_digest
        ):
            return ChangeReviewState.BLOCKED

        if self.testing.state == TestRunState.UNAVAILABLE:
            return ChangeReviewState.TESTING_UNAVAILABLE

        if self.testing.state == TestRunState.BLOCKED:
            return ChangeReviewState.BLOCKED

        if self.testing.state != TestRunState.PASSED:
            return ChangeReviewState.TEST_FAILED

        if self.testing.outcome is None:
            return ChangeReviewState.BLOCKED

        return ChangeReviewState.READY_FOR_OWNER

    @property
    def ready_for_owner(self) -> bool:
        return self.state == ChangeReviewState.READY_FOR_OWNER

    @property
    def digest(self) -> str:
        payload = {
            "schema": 1,
            "state": self.state.value,
            "report": asdict(self),
        }

        return hashlib.sha256(
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()


class ChangeReviewService:
    def __init__(
        self,
        testing: AutomaticTestingService | None = None,
        *,
        max_reviews: int = 128,
    ) -> None:
        if testing is not None and type(testing) is not AutomaticTestingService:
            raise TypeError("Invalid testing service")

        if type(max_reviews) is not int or not 1 <= max_reviews <= 1000:
            raise ValueError("Invalid review capacity")

        self._security = CodeSecurityReviewer()
        self._testing = testing or AutomaticTestingService()
        self._max_reviews = max_reviews
        self._reports = OrderedDict()
        self._lock = RLock()

    async def review(
        self,
        proposal: CodeChangeProposal,
        originals: dict[str, bytes | None],
        patch: PatchSet,
        *,
        baseline_revision: str,
    ) -> ChangeReviewReport:

        if isinstance(originals, dict):
            originals = dict(originals)

        security = self._security.review(
            proposal, originals, patch
        )

        revision = (
            baseline_revision
            if isinstance(baseline_revision, str)
            and re.fullmatch(
                r"(?:[a-f0-9]{40}|[a-f0-9]{64})",
                baseline_revision,
            )
            else None
        )

        testing = None

        if security.state != SecurityReviewState.BLOCKED and revision:
            testing = await self._testing.run(
                proposal,
                originals,
                patch,
                baseline_revision=revision,
            )

        files = tuple(
            ReviewFile(
                path=item.path,
                operation=item.operation,
                before_sha256=item.before_sha256,
                after_sha256=item.after_sha256,
                added_lines=item.added_lines,
                removed_lines=item.removed_lines,
            )
            for item in patch.files
        ) if security.validation.valid else ()

        report = ChangeReviewReport(
            review_id=uuid4().hex,
            baseline_revision=revision,
            security=security,
            testing=testing,
            files=files,
        )

        with self._lock:
            self._reports[report.review_id] = report

            while len(self._reports) > self._max_reviews:
                self._reports.popitem(last=False)

        return report

    def get(self, review_id: str) -> ChangeReviewReport | None:
        with self._lock:
            return self._reports.get(review_id)

    def list_reports(self) -> tuple[ChangeReviewReport, ...]:
        with self._lock:
            return tuple(self._reports.values())

    def remove(self, review_id: str) -> bool:
        with self._lock:
            return self._reports.pop(review_id, None) is not None
