import asyncio
import pytest

from development_manager.execution.autonomous_repair import (
    AutonomousRepairService, RepairState,
)
from development_manager.execution.code_generation import (
    CodeGenerationService, CodeGenerationRequest,
    CodeGenerationResult, GenerationTarget,
)
from development_manager.execution.code_change_proposal import (
    CodeChangeProposal, ProposedFileChange, ChangeOperation,
)
from development_manager.execution.automatic_testing import (
    AutomaticTestingService, SandboxTestBackend, SandboxTestOutcome,
)
from development_manager.execution.change_review import ChangeReviewService
from development_manager.execution.sandbox_diagnostics import SandboxTestDiagnostic


PATH = "jarvis/example.py"
REVISION = "a" * 40
TEST_ID = "jarvis.tests.test_example.test_value"

PASS = SandboxTestOutcome(0, 5, 0, 0)

FAIL = SandboxTestOutcome(
    1, 4, 1, 0,
    diagnostics=(SandboxTestDiagnostic("failure", TEST_ID),),
)


def make_request(path=PATH):
    return CodeGenerationRequest(
        task_id="REPAIR-001",
        instruction="Return value 42.",
        targets=(
            GenerationTarget(
                path=path,
                operation=ChangeOperation.MODIFY,
                base_content="def value():\n    return 1\n",
            ),
        ),
    )


class ProbeGenerator(CodeGenerationService):

    def __init__(self, values, path=PATH):
        self.values = iter(values)
        self.calls = []
        self.path = path

    async def generate(self, request, selection=None):
        self.calls.append(request)
        value = next(self.values)

        if isinstance(value, BaseException):
            raise value

        if value is None:
            return CodeGenerationResult(False, error="Failed")

        proposal = CodeChangeProposal(
            task_id=request.task_id,
            summary=f"Attempt {len(self.calls)}",
            changes=(
                ProposedFileChange(
                    path=self.path,
                    operation=ChangeOperation.MODIFY,
                    content=f"def value():\n    return {value}\n",
                    base_sha256=request.targets[0].base_sha256,
                ),
            ),
        )

        return CodeGenerationResult(True, proposal)


class ProbeBackend(SandboxTestBackend):

    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = []

    async def run_tests(self, request, *, timeout_seconds):
        self.calls.append(request)
        return next(self.outcomes)


def setup(values, outcomes, *, limit=3, path=PATH):
    generator = ProbeGenerator(values, path)
    backend = ProbeBackend(outcomes)

    service = AutonomousRepairService(
        generator,
        ChangeReviewService(
            AutomaticTestingService(backend)
        ),
        max_attempts=limit,
    )

    return service, generator, backend


async def run(service, request=None, revision=REVISION):
    return await service.run(
        make_request() if request is None else request,
        baseline_revision=revision,
    )

async def test_success():
    service, generator, backend = setup([42], [PASS])
    result = await run(service)

    assert result.state == RepairState.READY_FOR_OWNER
    assert len(result.attempts) == 1
    assert result.review.ready_for_owner
    assert result.review.testing.patch_digest == result.patch.digest


async def test_repair():
    service, generator, backend = setup([41, 42], [FAIL, PASS])
    result = await run(service)

    assert result.state == RepairState.READY_FOR_OWNER
    assert len(result.attempts) == 2
    assert len(backend.calls) == 2
    assert TEST_ID in generator.calls[1].instruction
    assert generator.calls[0].targets == generator.calls[1].targets


async def test_repeated():
    service, generator, backend = setup([41, 41], [FAIL])
    result = await run(service)

    assert result.state == RepairState.REPEATED
    assert len(generator.calls) == 2
    assert len(backend.calls) == 1
    assert result.proposal is None


async def test_exhausted():
    service, generator, backend = setup(
        [40, 41, 43], [FAIL, FAIL, FAIL]
    )
    result = await run(service)

    assert result.state == RepairState.EXHAUSTED
    assert len(result.attempts) == 3
    assert len(backend.calls) == 3


@pytest.mark.parametrize("outcome", [
    SandboxTestOutcome(1, 4, 1, 0),
    SandboxTestOutcome(
        1, 4, 1, 0,
        diagnostics=(SandboxTestDiagnostic("failure"),),
    ),
    SandboxTestOutcome(2, 0, 0, 1),
    SandboxTestOutcome(0, 4, 0, 0, 1),
    SandboxTestOutcome(1, 3, 1, 1),
])
async def test_nonrepairable(outcome):
    service, generator, backend = setup([41], [outcome])
    result = await run(service)

    assert result.state == RepairState.BLOCKED
    assert len(generator.calls) == 1
    assert result.proposal is None


async def test_generation_failure():
    service, generator, backend = setup([None], [])
    assert (await run(service)).state == RepairState.GENERATION_FAILED
    assert backend.calls == []


async def test_target_mismatch():
    service, generator, backend = setup(
        [42], [], path="jarvis/other.py"
    )
    assert (await run(service)).state == RepairState.BLOCKED
    assert backend.calls == []


@pytest.mark.parametrize("revision", ["", "a" * 39, None])
async def test_invalid_revision(revision):
    service, generator, backend = setup([], [])
    result = await run(service, revision=revision)

    assert result.state == RepairState.BLOCKED
    assert generator.calls == []


@pytest.mark.parametrize("limit", [0, 6, True, None])
def test_invalid_limit(limit):
    with pytest.raises(ValueError):
        setup([], [], limit=limit)


async def test_cancellation():
    service, generator, backend = setup(
        [asyncio.CancelledError()], []
    )

    with pytest.raises(asyncio.CancelledError):
        await run(service)


async def test_unexpected_error():
    service, generator, backend = setup(
        [RuntimeError("Probe error")], []
    )
    assert (await run(service)).state == RepairState.ERROR


async def test_unavailable():
    generator = ProbeGenerator([42])

    service = AutonomousRepairService(
        generator,
        ChangeReviewService(AutomaticTestingService()),
    )

    assert (await run(service)).state == RepairState.BLOCKED


@pytest.mark.parametrize("path", [
    "jarvis/tests/test_example.py",
    "jarvis/conftest.py",
    "jarvis/example_test.py",
])
async def test_protected_tests(path):
    service, generator, backend = setup([], [])
    result = await run(service, make_request(path))

    assert result.state == RepairState.BLOCKED
    assert generator.calls == []
    assert backend.calls == []
