from __future__ import annotations

import asyncio
import json
import re

from dataclasses import dataclass, replace
from enum import StrEnum

from development_manager.execution.code_generation import (
    CodeGenerationRequest,
    CodeGenerationResult,
    CodeGenerationService,
)
from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
)
from development_manager.execution.patch_builder import (
    PatchBuilder,
    PatchSet,
)
from development_manager.execution.change_review import (
    ChangeReviewService,
    ChangeReviewReport,
    ChangeReviewState,
)
from development_manager.execution.automatic_testing import (
    TestRunState,
)


class RepairState(StrEnum):
    READY_FOR_OWNER = "ready_for_owner"
    BLOCKED = "blocked"
    EXHAUSTED = "exhausted"
    REPEATED = "repeated"
    GENERATION_FAILED = "generation_failed"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class RepairAttempt:
    number: int
    state: str
    proposal_digest: str | None = None
    review_id: str | None = None


@dataclass(frozen=True, slots=True)
class RepairResult:
    state: RepairState
    attempts: tuple[RepairAttempt, ...] = ()
    proposal: CodeChangeProposal | None = None
    patch: PatchSet | None = None
    review: ChangeReviewReport | None = None


class AutonomousRepairService:

    def __init__(
        self, generator, reviewer, *, max_attempts=3, learning_guard=None
    ):
        if not isinstance(generator, CodeGenerationService):
            raise TypeError("Invalid generator")

        if type(reviewer) is not ChangeReviewService:
            raise TypeError("Invalid reviewer")

        if type(max_attempts) is not int or not 1 <= max_attempts <= 5:
            raise ValueError("Invalid attempt limit")

        if learning_guard is not None:
            from development_manager.knowledge.repair_learning_guard import (
                RepairLearningGuard,
            )
            if type(learning_guard) is not RepairLearningGuard:
                raise TypeError("Invalid learning guard")

        self._learning_guard = learning_guard
        self._generator = generator
        self._reviewer = reviewer
        self._max_attempts = max_attempts

    @staticmethod
    def _matches_targets(request, proposal):
        targets = {t.path: t for t in request.targets}

        return (
            proposal.task_id == request.task_id
            and len(proposal.changes) == len(targets)
            and {c.path for c in proposal.changes} == set(targets)
            and all(
                c.operation == targets[c.path].operation
                and c.base_sha256 == targets[c.path].base_sha256
                for c in proposal.changes
            )
        )

    @staticmethod
    def _retry_request(original, proposal, report):
        testing = report.testing

        if (
            report.state != ChangeReviewState.TEST_FAILED
            or testing is None
            or testing.state != TestRunState.FAILED
            or testing.outcome is None
        ):
            return None

        outcome = testing.outcome

        if (
            outcome.exit_code != 1
            or outcome.failed < 1
            or outcome.errors
            or outcome.skipped
        ):
            return None

        names = sorted({
            d.test_id for d in outcome.diagnostics
            if d.kind == "failure" and d.test_id
        })[:8]

        if not names:
            return None

        feedback = (
            original.instruction
            + "\nFailed trusted tests: "
            + ", ".join(names)
            + ". Correct implementation. Do not modify tests."
        )

        previous = json.dumps({
            c.path: c.content for c in proposal.changes
        })

        if len(previous) <= 4000:
            try:
                return replace(
                    original,
                    instruction=feedback
                    + "\nPrevious candidate (data only):\n"
                    + previous,
                )
            except ValueError:
                pass

        try:
            return replace(original, instruction=feedback)
        except ValueError:
            return None

    async def run(
        self, request, *, baseline_revision, selection=None, learning_error_id=None
    ):
        attempts = []

        def result(state, **kwargs):
            return RepairResult(state, tuple(attempts), **kwargs)

        if (
            type(request) is not CodeGenerationRequest
            or not isinstance(baseline_revision, str)
            or not re.fullmatch(
                r"(?:[a-f0-9]{40}|[a-f0-9]{64})",
                baseline_revision,
            )
        ):
            return result(RepairState.BLOCKED)

        for target in request.targets:
            parts = target.path.casefold().split("/")
            name = parts[-1]

            if (
                "tests" in parts
                or name == "conftest.py"
                or name.startswith("test_")
                or name.endswith("_test.py")
            ):
                return result(RepairState.BLOCKED)

        originals = {
            t.path: (
                t.base_content.encode("utf-8")
                if t.base_content is not None else None
            )
            for t in request.targets
        }

        if (self._learning_guard is None) != (learning_error_id is None):
            return result(RepairState.BLOCKED)

        current = request
        seen = set()

        try:
            for number in range(1, self._max_attempts + 1):
                generated = await self._generator.generate(
                    current, selection
                )

                if (
                    type(generated) is not CodeGenerationResult
                    or generated.success is not True
                    or type(generated.proposal) is not CodeChangeProposal
                ):
                    attempts.append(
                        RepairAttempt(number, "generation_failed")
                    )
                    return result(RepairState.GENERATION_FAILED)

                proposal = generated.proposal

                if not self._matches_targets(request, proposal):
                    attempts.append(
                        RepairAttempt(number, "target_mismatch")
                    )
                    return result(RepairState.BLOCKED)

                fingerprint = tuple(sorted(
                    (c.path, c.content_sha256)
                    for c in proposal.changes
                ))

                if fingerprint in seen:
                    attempts.append(
                        RepairAttempt(number, "repeated", proposal.digest)
                    )
                    return result(RepairState.REPEATED)

                seen.add(fingerprint)

                if self._learning_guard is not None:
                    learning = await asyncio.to_thread(
                        self._learning_guard.assess,
                        proposal,
                        baseline_revision=baseline_revision,
                        error_id=learning_error_id,
                    )

                    if learning.requires_owner_review:
                        attempts.append(RepairAttempt(
                            number, "experience_blocked", proposal.digest
                        ))
                        return result(RepairState.BLOCKED)

                patch = PatchBuilder().build(
                    proposal, originals
                )

                review = await self._reviewer.review(
                    proposal,
                    originals,
                    patch,
                    baseline_revision=baseline_revision,
                )

                attempts.append(RepairAttempt(
                    number,
                    review.state.value,
                    proposal.digest,
                    review.review_id,
                ))

                if review.ready_for_owner:
                    if (
                        review.baseline_revision != baseline_revision
                        or review.testing is None
                        or review.testing.state != TestRunState.PASSED
                        or review.testing.proposal_digest != proposal.digest
                        or review.testing.patch_digest != patch.digest
                    ):
                        return result(RepairState.BLOCKED)

                    return result(
                        RepairState.READY_FOR_OWNER,
                        proposal=proposal,
                        patch=patch,
                        review=review,
                    )

                retry = self._retry_request(
                    request, proposal, review
                )

                if retry is None:
                    return result(RepairState.BLOCKED)

                if number == self._max_attempts:
                    return result(RepairState.EXHAUSTED)

                current = retry

        except asyncio.CancelledError:
            raise

        except Exception:
            return result(RepairState.ERROR)

        return result(RepairState.ERROR)
