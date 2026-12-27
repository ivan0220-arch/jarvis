import asyncio
import hashlib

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
    TestRunState as State,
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
        self.calls.append((request, timeout_seconds))

        if self.handler is not None:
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
        task_id="TEST-AUTOMATIC",
        summary="Automatic testing",
        changes=(change,),
    )

    originals = {PATH: original}
    patch = PatchBuilder().build(proposal, originals)

    return proposal, originals, patch


async def run(backend=None, args=None, revision=REVISION, timeout=600):
    service = AutomaticTestingService(
        backend, timeout_seconds=timeout
    )

    return await service.run(
        *(prepare() if args is None else args),
        baseline_revision=revision,
    )


async def test_no_backend():
    result = await run()

    assert result.state == State.UNAVAILABLE
    assert not result.successful


@pytest.mark.parametrize("revision", ["a" * 40, "b" * 64])
async def test_successful_testing(revision):
    backend = ProbeBackend()
    args = prepare()

    result = await run(backend, args, revision)

    assert result.state == State.PASSED
    assert result.successful
    assert result.outcome.passed == 10
    assert result.proposal_digest == args[0].digest
    assert result.patch_digest == args[2].digest

    request, timeout = backend.calls[0]

    assert request.baseline_revision == revision
    assert request.proposal_digest == args[0].digest
    assert request.patch_digest == args[2].digest
    assert request.files[0].content == b"value = 42\n"
    assert timeout == 600
    assert len(backend.calls) == 1


async def test_original_hash_transferred():
    backend = ProbeBackend()

    await run(backend, prepare("value = 2\n", b"value = 1\n"))

    item = backend.calls[0][0].files[0]

    assert item.base_sha256 == hashlib.sha256(b"value = 1\n").hexdigest()
    assert item.content_sha256 == hashlib.sha256(b"value = 2\n").hexdigest()
    assert item.operation == ChangeOperation.MODIFY


async def test_generated_code_not_executed_on_host(tmp_path):
    target = tmp_path / "unexpected.txt"

    result = await run(
        ProbeBackend(),
        prepare(f"open({str(target)!r}, 'w').write('data')\n"),
    )

    assert result.successful
    assert not target.exists()


@pytest.mark.parametrize("outcome,expected", [
    (SandboxTestOutcome(1, 5, 1, 0), State.FAILED),
    (SandboxTestOutcome(0, 5, 1, 0), State.FAILED),
    (SandboxTestOutcome(0, 5, 0, 1), State.FAILED),
    (SandboxTestOutcome(0, 5, 0, 0, 1), State.FAILED),
    (SandboxTestOutcome(0, 0, 0, 0), State.ERROR),
    (SandboxTestOutcome(5, 0, 0, 0), State.ERROR),
    (SandboxTestOutcome(2, 0, 0, 1), State.ERROR),
    (SandboxTestOutcome(3, 0, 0, 1), State.ERROR),
    (SandboxTestOutcome(0, -1, 0, 0), State.ERROR),
    (SandboxTestOutcome(0, True, 0, 0), State.ERROR),
    (SandboxTestOutcome(0, 1000001, 0, 0), State.ERROR),
    ({"passed": 10}, State.ERROR),
    (None, State.ERROR),
])
async def test_backend_outcomes(outcome, expected):
    backend = ProbeBackend(outcome)

    result = await run(backend)

    assert result.state == expected
    assert not result.successful
    assert len(backend.calls) == 1


@pytest.mark.parametrize("revision", [
    None,
    "",
    "a" * 39,
    "g" * 40,
    "/tmp/revision",
])
async def test_invalid_baseline_revision(revision):
    backend = ProbeBackend()
    result = await run(backend, revision=revision)

    assert result.state == State.BLOCKED
    assert backend.calls == []


@pytest.mark.parametrize("timeout", [
    True, 0, 0.001, 901, float("nan"),
])
def test_invalid_timeout(timeout):
    with pytest.raises(ValueError):
        AutomaticTestingService(timeout_seconds=timeout)


def test_invalid_backend():
    with pytest.raises(TypeError):
        AutomaticTestingService(object())


async def test_invalid_code_blocked():
    backend = ProbeBackend()

    result = await run(backend, prepare("return 1\n"))

    assert result.state == State.BLOCKED
    assert backend.calls == []


async def test_stale_original_blocked():
    backend = ProbeBackend()
    proposal, _, patch = prepare("value = 2\n", b"value = 1\n")

    result = await run(
        backend,
        (proposal, {PATH: b"value = 3\n"}, patch),
    )

    assert result.state == State.BLOCKED
    assert backend.calls == []


async def test_forged_patch_blocked():
    backend = ProbeBackend()
    proposal, originals, patch = prepare()

    patch = replace(patch, proposal_digest="0" * 64)

    result = await run(backend, (proposal, originals, patch))

    assert result.state == State.BLOCKED
    assert backend.calls == []


async def test_secret_blocked():
    backend = ProbeBackend()
    secret = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"

    result = await run(
        backend, prepare(f"value = {secret!r}\n")
    )

    assert result.state == State.BLOCKED
    assert backend.calls == []
    assert secret not in repr(result)


async def test_backend_failure():
    async def handler(request):
        raise RuntimeError("private-error-marker")

    backend = ProbeBackend(handler=handler)
    result = await run(backend)

    assert result.state == State.ERROR
    assert "private-error-marker" not in repr(result)
    assert len(backend.calls) == 1


async def test_execution_timeout():
    async def handler(request):
        await asyncio.Event().wait()

    backend = ProbeBackend(handler=handler)
    result = await run(backend, timeout=0.05)

    assert result.state == State.TIMEOUT
    assert not result.successful
    assert len(backend.calls) == 1


async def test_cancellation_suppression_cannot_report_success():
    async def handler(request):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            return SUCCESS

    backend = ProbeBackend(handler=handler)
    result = await run(backend, timeout=0.05)

    assert result.state == State.TIMEOUT
    assert not result.successful


async def test_external_cancellation():
    entered = asyncio.Event()
    finished = asyncio.Event()

    async def handler(request):
        entered.set()

        try:
            await asyncio.Event().wait()
        finally:
            finished.set()

    backend = ProbeBackend(handler=handler)
    task = asyncio.create_task(run(backend))

    await asyncio.wait_for(entered.wait(), timeout=3)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert finished.is_set()
    assert len(backend.calls) == 1
