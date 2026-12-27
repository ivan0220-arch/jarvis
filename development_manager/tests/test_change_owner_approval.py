import asyncio

from dataclasses import replace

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

from development_manager.execution.change_review import ChangeReviewService

from development_manager.execution.change_owner_approval import (
    ChangeOwnerApproval,
    ChangeApprovalError,
)


OWNER = object()
REVISION = "a" * 40
PATH = "jarvis/example.py"


class ProbeBackend(SandboxTestBackend):
    async def run_tests(self, request, *, timeout_seconds):
        return SandboxTestOutcome(0, 10, 0, 0)


async def prepare(ready=True):
    service = ChangeReviewService(
        AutomaticTestingService(ProbeBackend() if ready else None)
    )

    proposal = CodeChangeProposal(
        task_id="TEST-OWNER",
        summary="Owner approval test",
        changes=(
            ProposedFileChange(
                path=PATH,
                operation=ChangeOperation.CREATE,
                content="value = 42\n",
            ),
        ),
    )

    originals = {PATH: None}
    patch = PatchBuilder().build(proposal, originals)

    report = await service.review(
        proposal, originals, patch,
        baseline_revision=REVISION,
    )

    return service, report


def make_gate(service, **kwargs):
    kwargs.setdefault("owner_authorizer", lambda context: context is OWNER)
    return ChangeOwnerApproval(service, **kwargs)


async def start(gate, report):
    task = asyncio.create_task(
        gate.request_approval(report.review_id, report.digest)
    )

    for _ in range(100):
        pending = gate.list_pending()

        if pending:
            return task, pending[0]

        if task.done():
            pytest.fail("Approval request did not become pending")

        await asyncio.sleep(0)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    pytest.fail("Approval request missing")


def decide(gate, pending, **kwargs):
    arguments = {
        "review_id": pending.review_id,
        "request_id": pending.request_id,
        "review_digest": pending.review_digest,
        "owner_context": OWNER,
        "grant": True,
    }

    arguments.update(kwargs)
    return gate.decide(**arguments)


async def approve(gate, report):
    task, pending = await start(gate, report)
    assert decide(gate, pending)

    permit = await task
    assert permit is not None

    return permit


def consume(gate, permit, **kwargs):
    arguments = {
        "baseline_revision": permit.baseline_revision,
        "proposal_digest": permit.proposal_digest,
        "patch_digest": permit.patch_digest,
    }

    arguments.update(kwargs)
    return gate.consume(permit, **arguments)


async def test_default_denies_without_authorizer():
    service, report = await prepare()
    gate = ChangeOwnerApproval(service)

    assert await gate.request_approval(report.review_id, report.digest) is None
    assert gate.list_pending() == ()


async def test_owner_grants_permit():
    service, report = await prepare()
    gate = make_gate(service)

    permit = await approve(gate, report)

    assert permit.review_digest == report.digest
    assert permit.baseline_revision == REVISION
    assert permit.proposal_digest == report.security.validation.proposal_digest
    assert permit.patch_digest == report.security.validation.patch_digest
    assert permit.permit_id not in repr(permit)
    assert gate.list_pending() == ()


async def test_auto_approval_environment_ignored(monkeypatch):
    monkeypatch.setenv("DM_AUTO_APPROVE", "1")

    service, report = await prepare()
    gate = make_gate(service)

    task, pending = await start(gate, report)

    assert not task.done()
    assert decide(gate, pending)
    assert await task is not None


async def test_owner_rejects():
    service, report = await prepare()
    gate = make_gate(service)

    task, pending = await start(gate, report)

    assert decide(gate, pending, grant=False)
    assert await task is None


async def test_non_owner_cannot_grant():
    service, report = await prepare()
    gate = make_gate(service)

    task, pending = await start(gate, report)

    assert not decide(gate, pending, owner_context=object())
    assert not task.done()

    assert decide(gate, pending)
    assert await task is not None


def broken_authorizer(context):
    raise RuntimeError("Authorization failure")


@pytest.mark.parametrize("authorizer", [
    lambda context: 1,
    broken_authorizer,
])
async def test_authorizer_fails_closed(authorizer):
    service, report = await prepare()
    gate = make_gate(service, owner_authorizer=authorizer)

    task, pending = await start(gate, report)

    assert not decide(gate, pending)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_wrong_review_digest():
    service, report = await prepare()
    gate = make_gate(service)

    assert await gate.request_approval(report.review_id, "0" * 64) is None


async def test_unready_review():
    service, report = await prepare(ready=False)
    gate = make_gate(service)

    assert await gate.request_approval(report.review_id, report.digest) is None


async def test_unknown_review():
    service, report = await prepare()
    gate = make_gate(service)

    assert await gate.request_approval("unknown", report.digest) is None


async def test_duplicate_pending_request():
    service, report = await prepare()
    gate = make_gate(service)

    task, pending = await start(gate, report)

    assert await gate.request_approval(report.review_id, report.digest) is None
    assert decide(gate, pending)
    assert await task is not None


async def test_reapproval_after_grant_blocked():
    service, report = await prepare()
    gate = make_gate(service)

    await approve(gate, report)

    assert await gate.request_approval(report.review_id, report.digest) is None


async def test_reapproval_after_rejection_blocked():
    service, report = await prepare()
    gate = make_gate(service)

    task, pending = await start(gate, report)

    assert decide(gate, pending, grant=False)
    assert await task is None
    assert await gate.request_approval(report.review_id, report.digest) is None


async def test_approval_timeout():
    service, report = await prepare()
    gate = make_gate(service, timeout=0.05)

    task, pending = await start(gate, report)

    assert await task is None
    assert not decide(gate, pending)
    assert gate.list_pending() == ()


async def test_approval_cancellation():
    service, report = await prepare()
    gate = make_gate(service)

    task, pending = await start(gate, report)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert gate.list_pending() == ()
    assert not decide(gate, pending)


async def test_removed_review_before_permit_issuance():
    service, report = await prepare()
    gate = make_gate(service)

    task, pending = await start(gate, report)

    assert decide(gate, pending)
    service.remove(report.review_id)

    assert await task is None


async def test_permit_single_use():
    service, report = await prepare()
    gate = make_gate(service)
    permit = await approve(gate, report)

    assert consume(gate, permit)
    assert not consume(gate, permit)


async def test_expired_permit():
    service, report = await prepare()
    now = [100.0]
    gate = make_gate(service, clock=lambda: now[0], permit_ttl=10)

    permit = await approve(gate, report)

    now[0] = 110.0

    assert not consume(gate, permit)


async def test_clock_moves_backwards():
    service, report = await prepare()
    now = [100.0]
    gate = make_gate(service, clock=lambda: now[0])

    permit = await approve(gate, report)

    now[0] = 99.0

    assert not consume(gate, permit)


async def test_review_removed_after_approval():
    service, report = await prepare()
    gate = make_gate(service)
    permit = await approve(gate, report)

    service.remove(report.review_id)

    assert not consume(gate, permit)


async def test_forged_permit_id():
    service, report = await prepare()
    gate = make_gate(service)
    permit = await approve(gate, report)

    forged = replace(permit, permit_id="0" * 32)

    assert not consume(gate, forged)
    assert consume(gate, permit)


@pytest.mark.parametrize("field,value", [
    ("baseline_revision", "b" * 40),
    ("proposal_digest", "0" * 64),
    ("patch_digest", "0" * 64),
])
async def test_permit_binding(field, value):
    service, report = await prepare()
    gate = make_gate(service)
    permit = await approve(gate, report)

    assert not consume(gate, permit, **{field: value})
    assert consume(gate, permit)


async def test_modified_permit_digest():
    service, report = await prepare()
    gate = make_gate(service)
    permit = await approve(gate, report)

    assert not consume(
        gate, replace(permit, review_digest="0" * 64)
    )


async def test_permit_invalid_after_restart():
    service, report = await prepare()
    gate = make_gate(service)
    permit = await approve(gate, report)

    new_gate = make_gate(service)

    assert not consume(new_gate, permit)


@pytest.mark.parametrize("field,value", [
    ("review_id", "unknown"),
    ("request_id", "unknown"),
    ("review_digest", "0" * 64),
])
async def test_invalid_decision_binding(field, value):
    service, report = await prepare()
    gate = make_gate(service)
    task, pending = await start(gate, report)

    assert not decide(gate, pending, **{field: value})
    assert decide(gate, pending)
    assert await task is not None


async def test_invalid_grant_type():
    service, report = await prepare()
    gate = make_gate(service)
    task, pending = await start(gate, report)

    assert not decide(gate, pending, grant=1)
    assert decide(gate, pending, grant=False)
    assert await task is None


@pytest.mark.parametrize("field,value", [
    ("timeout", True),
    ("timeout", 0),
    ("timeout", 901),
    ("permit_ttl", float("nan")),
    ("permit_ttl", 0),
    ("permit_ttl", 901),
])
def test_invalid_time_limits(field, value):
    with pytest.raises(ValueError):
        make_gate(ChangeReviewService(), **{field: value})


def test_invalid_authorizer():
    with pytest.raises(TypeError):
        make_gate(ChangeReviewService(), owner_authorizer=True)


def test_invalid_review_service():
    with pytest.raises(TypeError):
        ChangeOwnerApproval(object())


def test_invalid_clock():
    with pytest.raises(TypeError):
        make_gate(ChangeReviewService(), clock=42)


async def test_non_finite_clock():
    service, report = await prepare()
    gate = make_gate(service, clock=lambda: float("nan"))

    with pytest.raises(ChangeApprovalError):
        await gate.request_approval(report.review_id, report.digest)

    assert gate.list_pending() == ()
