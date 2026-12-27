import asyncio
import json

from dataclasses import replace
from types import SimpleNamespace

import pytest

from development_manager.execution.code_change_proposal import ChangeOperation

from development_manager.execution.code_generation import (
    CodeGenerationRequest,
    GenerationTarget,
    CodeGenerationError,
    parse_generated_code,
)

from development_manager.execution.patch_builder import PatchBuilder

from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
    SandboxTestBackend,
    SandboxTestOutcome,
)

from development_manager.execution.change_review import (
    ChangeReviewService,
    ChangeReviewState,
)

from development_manager.execution.change_owner_approval import ChangeOwnerApproval

from development_manager.execution.controlled_apply import (
    ControlledApplyService,
    ApplyState,
)

from development_manager.execution.memory_apply_backend import MemoryApplyBackend

from development_manager.execution.change_rollback import (
    ControlledRollbackService,
    RollbackState,
)


REVISION = "a" * 40
PATH = "jarvis/example.py"
SECOND = "jarvis/second.py"
OWNER = object()


class ProbeBackend(SandboxTestBackend):
    def __init__(self, outcome=None, handler=None):
        self.outcome = outcome or SandboxTestOutcome(0, 10, 0, 0)
        self.handler = handler
        self.calls = []

    async def run_tests(self, request, *, timeout_seconds):
        self.calls.append(request)

        if self.handler:
            return await self.handler(request)

        return self.outcome


def make_request(originals):
    return CodeGenerationRequest(
        task_id="TEST-END-TO-END",
        instruction="Implement requested changes",
        targets=tuple(
            GenerationTarget(
                path=path,
                operation=(
                    ChangeOperation.CREATE
                    if before is None
                    else ChangeOperation.MODIFY
                ),
                base_content=(
                    None if before is None else before.decode("utf-8")
                ),
            )
            for path, before in originals.items()
        ),
    )


def generated(originals, updates):
    raw = json.dumps({
        "summary": "Implement requested changes",
        "changes": [
            {"path": path, "content": content}
            for path, content in updates.items()
        ],
    })

    return parse_generated_code(raw, make_request(originals))


async def prepare(
    backend, updates=None, *,
    enabled=True, outcome=None, handler=None,
    tamper=False, approval_timeout=120,
):
    updates = {PATH: "value = 42\n"} if updates is None else updates

    snapshot = backend.snapshot(tuple(updates))
    originals = {item.path: item.content for item in snapshot.files}

    proposal = generated(originals, updates)
    patch = PatchBuilder().build(proposal, originals)

    if tamper:
        patch = replace(patch, proposal_digest="0" * 64)

    probe = ProbeBackend(outcome, handler)

    reviews = ChangeReviewService(
        AutomaticTestingService(
            probe if enabled else None,
            timeout_seconds=0.05 if handler else 600,
        )
    )

    report = await reviews.review(
        proposal, originals, patch,
        baseline_revision=snapshot.baseline_revision,
    )

    gate = ChangeOwnerApproval(
        reviews,
        owner_authorizer=lambda context: context is OWNER,
        timeout=approval_timeout,
    )

    return SimpleNamespace(
        proposal=proposal, patch=patch, report=report,
        reviews=reviews, gate=gate, probe=probe, backend=backend,
        apply=ControlledApplyService(gate, backend),
        rollback=ControlledRollbackService(
            backend, owner_authorizer=lambda context: context is OWNER
        ),
    )


async def start_approval(flow):
    task = asyncio.create_task(
        flow.gate.request_approval(
            flow.report.review_id, flow.report.digest
        )
    )

    for _ in range(100):
        if flow.gate.list_pending():
            return task, flow.gate.list_pending()[0]

        await asyncio.sleep(0)

    task.cancel()
    pytest.fail("Missing approval request")


def decide(flow, pending, grant=True, owner=OWNER):
    return flow.gate.decide(
        pending.review_id,
        pending.request_id,
        pending.review_digest,
        owner_context=owner,
        grant=grant,
    )


async def approve(flow):
    task, pending = await start_approval(flow)
    assert decide(flow, pending)

    permit = await task
    assert permit is not None

    return permit


def read(backend, path=PATH):
    return backend.snapshot((path,)).files[0].content


async def test_complete_development_lifecycle():
    files = {PATH: b"value = 1\n", "jarvis/keep.py": b"pass\n"}
    backend = MemoryApplyBackend(REVISION, files)

    flow = await prepare(
        backend, {PATH: "value = 42\n", SECOND: "value = 2\n"}
    )

    assert flow.report.ready_for_owner
    assert read(backend) == b"value = 1\n"

    permit = await approve(flow)
    applied = flow.apply.apply(flow.proposal, permit)

    assert applied.successful
    assert read(backend) == b"value = 42\n"
    assert read(backend, SECOND) == b"value = 2\n"

    plan = flow.rollback.inspect(
        applied.transaction_id, owner_context=OWNER
    )

    restored = flow.rollback.rollback(
        applied.transaction_id, plan.digest, owner_context=OWNER
    )

    assert restored.successful
    assert read(backend) == b"value = 1\n"
    assert read(backend, SECOND) is None
    assert read(backend, "jarvis/keep.py") == b"pass\n"


def test_unauthorized_generated_file():
    with pytest.raises(CodeGenerationError):
        generated({PATH: None}, {SECOND: "value = 1\n"})


def test_generated_secret_rejected():
    secret = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"

    with pytest.raises(CodeGenerationError):
        generated({PATH: None}, {PATH: f"value = {secret!r}\n"})


async def test_invalid_generated_syntax():
    flow = await prepare(MemoryApplyBackend(REVISION, {}), {PATH: "return 1\n"})

    assert flow.report.state == ChangeReviewState.BLOCKED
    assert flow.probe.calls == []
    assert await flow.gate.request_approval(
        flow.report.review_id, flow.report.digest
    ) is None


async def test_sensitive_change_rejected_by_owner():
    flow = await prepare(MemoryApplyBackend(REVISION, {}), {PATH: "import os\n"})

    assert flow.report.security.findings

    task, pending = await start_approval(flow)

    assert decide(flow, pending, grant=False)
    assert await task is None
    assert read(flow.backend) is None


async def test_missing_sandbox_prevents_approval():
    flow = await prepare(MemoryApplyBackend(REVISION, {}), enabled=False)

    assert flow.report.state == ChangeReviewState.TESTING_UNAVAILABLE
    assert await flow.gate.request_approval(
        flow.report.review_id, flow.report.digest
    ) is None


async def test_failed_tests_prevent_approval():
    flow = await prepare(
        MemoryApplyBackend(REVISION, {}),
        outcome=SandboxTestOutcome(1, 5, 1, 0),
    )

    assert flow.report.state == ChangeReviewState.TEST_FAILED
    assert await flow.gate.request_approval(
        flow.report.review_id, flow.report.digest
    ) is None


async def test_timeout_prevents_approval():
    async def handler(request):
        await asyncio.Event().wait()

    flow = await prepare(MemoryApplyBackend(REVISION, {}), handler=handler)

    assert flow.report.state == ChangeReviewState.TEST_FAILED
    assert not flow.report.ready_for_owner


async def test_patch_tampering_blocks_pipeline():
    flow = await prepare(MemoryApplyBackend(REVISION, {}), tamper=True)

    assert flow.report.state == ChangeReviewState.BLOCKED
    assert flow.probe.calls == []


async def test_stale_source_after_approval():
    backend = MemoryApplyBackend(REVISION, {PATH: b"value = 1\n"})
    flow = await prepare(backend)
    permit = await approve(flow)

    backend._files[PATH] = b"value = 99\n"

    result = flow.apply.apply(flow.proposal, permit)

    assert result.state == ApplyState.CONFLICT
    assert read(backend) == b"value = 99\n"


async def test_non_owner_cannot_approve():
    flow = await prepare(MemoryApplyBackend(REVISION, {}))
    task, pending = await start_approval(flow)

    assert not decide(flow, pending, owner=object())
    assert read(flow.backend) is None

    assert decide(flow, pending)
    assert await task is not None


async def test_forged_permit_cannot_apply():
    flow = await prepare(MemoryApplyBackend(REVISION, {}))
    permit = await approve(flow)

    forged = replace(permit, permit_id="0" * 32)

    assert flow.apply.apply(flow.proposal, forged).state == ApplyState.BLOCKED
    assert read(flow.backend) is None
    assert flow.apply.apply(flow.proposal, permit).successful


async def test_forged_review_not_registered():
    flow = await prepare(MemoryApplyBackend(REVISION, {}))

    forged = replace(flow.report, review_id="f" * 32)

    assert await flow.gate.request_approval(
        forged.review_id, forged.digest
    ) is None


async def test_removed_review_invalidates_permit():
    flow = await prepare(MemoryApplyBackend(REVISION, {}))
    permit = await approve(flow)

    flow.reviews.remove(flow.report.review_id)

    assert flow.apply.apply(flow.proposal, permit).state == ApplyState.BLOCKED
    assert read(flow.backend) is None


async def test_new_revision_blocks_old_rollback():
    backend = MemoryApplyBackend(REVISION, {})
    first = await prepare(backend)

    applied = first.apply.apply(first.proposal, await approve(first))
    assert applied.successful

    second = await prepare(backend, {SECOND: "value = 99\n"})

    assert second.apply.apply(second.proposal, await approve(second)).successful

    plan = first.rollback.inspect(applied.transaction_id, owner_context=OWNER)

    result = first.rollback.rollback(
        applied.transaction_id, plan.digest, owner_context=OWNER
    )

    assert result.state == RollbackState.CONFLICT
    assert read(backend, SECOND) == b"value = 99\n"


async def test_unauthorized_rollback():
    flow = await prepare(MemoryApplyBackend(REVISION, {}))
    result = flow.apply.apply(flow.proposal, await approve(flow))

    plan = flow.rollback.inspect(result.transaction_id, owner_context=OWNER)

    assert flow.rollback.rollback(
        result.transaction_id, plan.digest, owner_context=object()
    ).state == RollbackState.BLOCKED


async def test_replay_after_rollback():
    flow = await prepare(MemoryApplyBackend(REVISION, {}))
    permit = await approve(flow)

    applied = flow.apply.apply(flow.proposal, permit)
    plan = flow.rollback.inspect(applied.transaction_id, owner_context=OWNER)

    assert flow.rollback.rollback(
        applied.transaction_id, plan.digest, owner_context=OWNER
    ).successful

    assert not flow.apply.apply(flow.proposal, permit).successful
    assert read(flow.backend) is None


async def test_generated_code_never_runs_on_host(tmp_path):
    target = tmp_path / "unexpected.txt"

    flow = await prepare(
        MemoryApplyBackend(REVISION, {}),
        {PATH: f"open({str(target)!r}, 'w').write('data')\n"},
    )

    assert flow.apply.apply(flow.proposal, await approve(flow)).successful
    assert not target.exists()


async def test_owner_approval_timeout():
    flow = await prepare(
        MemoryApplyBackend(REVISION, {}), approval_timeout=0.05
    )

    assert await flow.gate.request_approval(
        flow.report.review_id, flow.report.digest
    ) is None

    assert read(flow.backend) is None


async def test_tampered_rollback_digest():
    flow = await prepare(MemoryApplyBackend(REVISION, {}))
    applied = flow.apply.apply(flow.proposal, await approve(flow))

    result = flow.rollback.rollback(
        applied.transaction_id, "0" * 64, owner_context=OWNER
    )

    assert result.state == RollbackState.BLOCKED
    assert read(flow.backend) == b"value = 42\n"
