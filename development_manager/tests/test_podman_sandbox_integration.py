import hashlib
import json

import pytest

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ProposedFileChange,
    ChangeOperation,
)
from development_manager.execution.patch_builder import PatchBuilder
from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
    TestRunState,
)
from development_manager.execution.podman_sandbox_backend import (
    PodmanSandboxBackend,
)
from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner,
    SandboxProcessResult,
)


@pytest.mark.parametrize("value,expected", [
    (2, TestRunState.PASSED),
    (3, TestRunState.FAILED),
])
async def test_automatic_testing_backend_integration(
    monkeypatch, value, expected
):
    revision = "a" * 40
    path = "jarvis/example.py"
    test = "development_manager/tests/test_probe.py"

    original = b"value = 1\n"

    baseline = {
        path: original,
        test: b"def test_probe():\n    assert True\n",
    }

    runner = SandboxProcessRunner()

    async def execute(program, payload, *, timeout_seconds):
        data = json.loads(payload)

        assert data["baseline_revision"] == revision
        assert data["test_paths"] == [test]

        success = value == 2

        return SandboxProcessResult(
            0,
            json.dumps({
                "status": "tested",
                "exit_code": 0 if success else 1,
                "passed": 1 if success else 0,
                "failed": 0 if success else 1,
                "errors": 0,
                "skipped": 0,
            }).encode(),
        )

    monkeypatch.setattr(runner, "run", execute)

    backend = PodmanSandboxBackend(
        revision, baseline, (test,), runner=runner
    )

    proposal = CodeChangeProposal(
        task_id="PODMAN-INTEGRATION",
        summary="Sandbox integration",
        changes=(
            ProposedFileChange(
                path=path,
                operation=ChangeOperation.MODIFY,
                content=f"value = {value}\n",
                base_sha256=hashlib.sha256(original).hexdigest(),
            ),
        ),
    )

    originals = {path: original}
    patch = PatchBuilder().build(proposal, originals)

    result = await AutomaticTestingService(backend).run(
        proposal, originals, patch,
        baseline_revision=revision,
    )

    assert result.state == expected
    assert result.successful == (value == 2)
    assert result.proposal_digest == proposal.digest
    assert result.patch_digest == patch.digest
    assert baseline[path] == original
