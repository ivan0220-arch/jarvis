import asyncio
import hashlib

from dataclasses import replace, FrozenInstanceError

import pytest

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ProposedFileChange,
    ChangeOperation,
)

from development_manager.execution.patch_builder import PatchBuilder

from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
    SandboxTestBackend,
    SandboxTestOutcome,
)

from development_manager.execution.change_review import (
    ChangeReviewService,
    ChangeReviewState as State,
)


REVISION = "a" * 40
PATH = "jarvis/example.py"
SUCCESS = SandboxTestOutcome(0, 10, 0, 0)


class ProbeBackend(SandboxTestBackend):
    def __init__(self, outcome=SUCCESS, handler=None):
        self.outcome = outcome
        self.handler = handler
        self.calls = []

    async def run_tests(self, request, *, timeout_seconds):
        self.calls.append(request)

        if self.handler:
            return await self.handler(request)

        return self.outcome


def prepare(source="value = 42\n", original=None):
    change = ProposedFileChange(
        path=PATH,
        operation=(
            ChangeOperation.CREATE
            if original is None
            else ChangeOperation.MODIFY
        ),
        content=source,
        base_sha256=(
            hashlib.sha256(original).hexdigest()
            if original is not None
            else None
        ),
    )

    proposal = CodeChangeProposal(
        task_id="TEST-REVIEW",
        summary="Review changes",
        changes=(change,),
    )

    originals = {PATH: original}
    patch = PatchBuilder().build(proposal, originals)

    return proposal, originals, patch


def make_service(outcome=SUCCESS, handler=None):
    backend = ProbeBackend(outcome, handler)
    return ChangeReviewService(AutomaticTestingService(backend)), backend


async def review(service, args=None, revision=REVISION):
    return await service.review(
        *(prepare() if args is None else args),
        baseline_revision=revision,
    )


async def test_successful_review():
    service, backend = make_service()
    args = prepare()

    result = await review(service, args)

    assert result.state == State.READY_FOR_OWNER
    assert result.ready_for_owner
    assert result.testing.outcome.passed == 10
    assert result.security.validation.proposal_digest == args[0].digest
    assert result.security.validation.patch_digest == args[2].digest
    assert len(result.digest) == 64
    assert len(result.files) == 1
    assert result.files[0].path == PATH
    assert service.get(result.review_id) is result
    assert service.list_reports() == (result,)
    assert len(backend.calls) == 1


async def test_security_warning_requires_owner_review():
    service, _ = make_service()

    result = await review(service, prepare("import os\n"))

    assert result.ready_for_owner
    assert result.security.findings
    assert result.security.requires_owner_approval


async def test_testing_unavailable():
    result = await review(ChangeReviewService())

    assert result.state == State.TESTING_UNAVAILABLE
    assert not result.ready_for_owner


@pytest.mark.parametrize("outcome", [
    SandboxTestOutcome(1, 10, 1, 0),
    SandboxTestOutcome(0, 10, 0, 0, 1),
    SandboxTestOutcome(5, 0, 0, 0),
    SandboxTestOutcome(0, 0, 0, 0),
])
async def test_unsuccessful_testing(outcome):
    service, _ = make_service(outcome)

    result = await review(service)

    assert result.state == State.TEST_FAILED
    assert not result.ready_for_owner


async def test_invalid_python_blocked():
    service, backend = make_service()

    result = await review(service, prepare("return 1\n"))

    assert result.state == State.BLOCKED
    assert result.testing is None
    assert backend.calls == []


async def test_secret_blocked():
    service, backend = make_service()
    secret = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"

    result = await review(
        service, prepare(f"value = {secret!r}\n")
    )

    assert result.state == State.BLOCKED
    assert backend.calls == []
    assert secret not in repr(result)


async def test_stale_original_blocked():
    service, backend = make_service()
    proposal, _, patch = prepare("value = 2\n", b"value = 1\n")

    result = await review(
        service, (proposal, {PATH: b"value = 3\n"}, patch)
    )

    assert result.state == State.BLOCKED
    assert backend.calls == []


async def test_forged_patch_blocked():
    service, backend = make_service()
    proposal, originals, patch = prepare()

    patch = replace(patch, proposal_digest="0" * 64)

    result = await review(service, (proposal, originals, patch))

    assert result.state == State.BLOCKED
    assert backend.calls == []


@pytest.mark.parametrize("revision", [
    None, "", "A" * 40, "g" * 40,
])
async def test_invalid_revision(revision):
    service, backend = make_service()

    result = await review(service, revision=revision)

    assert result.state == State.BLOCKED
    assert backend.calls == []


@pytest.mark.parametrize("field,value", [
    ("proposal_digest", "0" * 64),
    ("patch_digest", "0" * 64),
    ("baseline_revision", "b" * 40),
])
async def test_mismatched_test_report(field, value):
    service, _ = make_service()
    result = await review(service)

    testing = replace(result.testing, **{field: value})
    forged = replace(result, testing=testing)

    assert forged.state == State.BLOCKED
    assert not forged.ready_for_owner


async def test_missing_test_outcome():
    service, _ = make_service()
    result = await review(service)

    forged = replace(
        result,
        testing=replace(result.testing, outcome=None),
    )

    assert forged.state == State.BLOCKED


async def test_unique_review_digest():
    service, _ = make_service()
    args = prepare()

    first = await review(service, args)
    second = await review(service, args)

    assert first.review_id != second.review_id
    assert first.digest != second.digest
    assert first.digest == first.digest


async def test_modified_report_digest():
    service, _ = make_service()
    result = await review(service)

    modified = replace(
        result,
        files=(replace(result.files[0], added_lines=999),),
    )

    assert modified.digest != result.digest
    assert service.get(result.review_id) is result


async def test_review_capacity():
    service = ChangeReviewService(max_reviews=2)

    first = await review(service)
    second = await review(service)
    third = await review(service)

    assert service.get(first.review_id) is None
    assert service.list_reports() == (second, third)


async def test_remove_report():
    service = ChangeReviewService()
    result = await review(service)

    assert service.remove(result.review_id)
    assert not service.remove(result.review_id)
    assert service.get(result.review_id) is None


async def test_report_immutable():
    service, _ = make_service()
    result = await review(service)

    with pytest.raises(FrozenInstanceError):
        result.review_id = "modified"


async def test_report_does_not_expose_source():
    service, _ = make_service()
    marker = "private-source-marker"

    result = await review(
        service, prepare(f"value = {marker!r}\n")
    )

    assert result.ready_for_owner
    assert marker not in repr(result)


async def test_cancelled_review_not_saved():
    entered = asyncio.Event()

    async def handler(request):
        entered.set()
        await asyncio.Event().wait()

    service, _ = make_service(handler=handler)
    task = asyncio.create_task(review(service))

    await asyncio.wait_for(entered.wait(), timeout=3)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert service.list_reports() == ()


@pytest.mark.parametrize("capacity", [
    True, 0, 1001, "1",
])
def test_invalid_capacity(capacity):
    with pytest.raises(ValueError):
        ChangeReviewService(max_reviews=capacity)


def test_invalid_testing_service():
    with pytest.raises(TypeError):
        ChangeReviewService(object())


async def test_timeout_not_ready_for_owner():
    async def handler(request):
        await asyncio.Event().wait()

    backend = ProbeBackend(handler=handler)

    service = ChangeReviewService(
        AutomaticTestingService(
            backend, timeout_seconds=0.05
        )
    )

    result = await review(service)

    assert result.state == State.TEST_FAILED
    assert not result.ready_for_owner
    assert len(backend.calls) == 1
