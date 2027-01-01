import asyncio
import hashlib
import json
import os

from types import SimpleNamespace
from uuid import uuid4

import pytest

from development_manager.execution.release_testing import (
    ReleaseTestingService,
)

from development_manager.execution.release_validator import (
    ReleaseValidator,
)

from development_manager.execution.versioned_filesystem_apply import (
    FilesystemApplyReceipt,
)

from development_manager.execution.automatic_testing import (
    SandboxTestBackend,
    SandboxTestOutcome,
    TestRunState as State,
)

from development_manager.execution.code_change_proposal import (
    ChangeOperation,
)


PATH = "jarvis/example.py"
TEST_PATH = "jarvis/tests/test_example.py"

ORIGINAL = b"def value():\n    return 1\n"
UPDATED = b"def value():\n    return 42\n"

TRUSTED_TEST = (
    b"from jarvis.example import value\n\n"
    b"def test_value():\n"
    b"    assert value() == 42\n"
)

BASELINE = {
    PATH: ORIGINAL,
    TEST_PATH: TRUSTED_TEST,
}

PASS = SandboxTestOutcome(0, 1, 0, 0)


class ProbeBackend(SandboxTestBackend):
    def __init__(self, outcome=PASS, error=None, wait=False):
        self.outcome = outcome
        self.error = error
        self.wait = wait
        self.calls = []
        self.entered = asyncio.Event()

    async def run_tests(self, request, *, timeout_seconds):
        self.calls.append(request)
        self.entered.set()

        if self.wait:
            await asyncio.Future()

        if self.error is not None:
            raise self.error

        return self.outcome


def setup(
    tmp_path,
    *,
    files=None,
    outcome=PASS,
    error=None,
    wait=False,
    timeout=600,
    real=False,
):
    root = tmp_path / "releases"
    root.mkdir()

    directory = root / "jarvis-release-test"
    directory.mkdir()

    if files is None:
        files = {
            PATH: UPDATED,
            TEST_PATH: TRUSTED_TEST,
        }

    entries = []

    for path, content in sorted(files.items()):
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

        entries.append({
            "path": path,
            "sha256": hashlib.sha256(content).hexdigest(),
        })

    transaction_id = uuid4().hex

    manifest = {
        "schema": 1,
        "transaction_id": transaction_id,
        "revision": "b" * 64,
        "preflight_digest": "c" * 64,
        "files": entries,
    }

    raw = json.dumps(
        manifest,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    (directory / "manifest.json").write_bytes(raw)

    receipt = FilesystemApplyReceipt(
        transaction_id=transaction_id,
        revision=manifest["revision"],
        directory=directory,
        manifest_sha256=hashlib.sha256(raw).hexdigest(),
    )

    backend = ProbeBackend(outcome, error, wait)

    service = ReleaseTestingService(
        ReleaseValidator(root),
        baseline_revision="a" * 40,
        baseline=BASELINE,
        test_paths=(TEST_PATH,),
        backend=None if real else backend,
        timeout_seconds=timeout,
    )

    return SimpleNamespace(
        receipt=receipt,
        backend=backend,
        service=service,
    )


async def run(env):
    return await env.service.run(
        env.receipt,
        env.receipt.manifest_sha256,
    )


async def test_release_passes(tmp_path):
    real = os.getenv("JARVIS_REAL_RELEASE_TEST") == "1"
    env = setup(tmp_path, real=real)

    report = await run(env)

    assert report.successful
    assert report.revision == env.receipt.revision
    assert report.transaction_id == env.receipt.transaction_id
    assert report.manifest_sha256 == env.receipt.manifest_sha256
    assert len(report.suite_digest) == 64
    assert report.outcome.passed == 1

    if not real:
        request = env.backend.calls[0]

        assert len(request.files) == 1
        assert request.files[0].path == PATH
        assert request.files[0].content == UPDATED
        assert request.files[0].operation == ChangeOperation.MODIFY
    else:
        print("REAL RELEASE TEST OK")


async def test_new_file_transferred(tmp_path):
    env = setup(tmp_path, files={
        PATH: UPDATED,
        TEST_PATH: TRUSTED_TEST,
        "jarvis/new_feature.py": b"enabled = True\n",
    })

    assert (await run(env)).successful

    changes = {
        item.path: item
        for item in env.backend.calls[0].files
    }

    assert changes["jarvis/new_feature.py"].operation == ChangeOperation.CREATE


async def test_missing_baseline_blocked(tmp_path):
    env = setup(tmp_path, files={PATH: UPDATED})

    assert (await run(env)).state == State.BLOCKED
    assert not env.backend.calls


async def test_modified_trusted_test_blocked(tmp_path):
    env = setup(tmp_path, files={
        PATH: UPDATED,
        TEST_PATH: b"def test_value():\n    assert True\n",
    })

    assert (await run(env)).state == State.BLOCKED
    assert not env.backend.calls


async def test_new_test_blocked(tmp_path):
    env = setup(tmp_path, files={
        PATH: UPDATED,
        TEST_PATH: TRUSTED_TEST,
        "jarvis/tests/test_extra.py": b"pass\n",
    })

    assert (await run(env)).state == State.BLOCKED


async def test_conftest_creation_blocked(tmp_path):
    env = setup(tmp_path, files={
        PATH: UPDATED,
        TEST_PATH: TRUSTED_TEST,
        "jarvis/conftest.py": b"pass\n",
    })

    assert (await run(env)).state == State.BLOCKED


async def test_no_changes_blocked(tmp_path):
    env = setup(tmp_path, files=BASELINE)

    assert (await run(env)).state == State.BLOCKED
    assert not env.backend.calls


async def test_modified_release_blocked(tmp_path):
    env = setup(tmp_path)

    (env.receipt.directory / PATH).write_bytes(
        b"tampered = True\n"
    )

    assert (await run(env)).state == State.BLOCKED
    assert not env.backend.calls


async def test_wrong_manifest_digest(tmp_path):
    env = setup(tmp_path)

    report = await env.service.run(
        env.receipt,
        "0" * 64,
    )

    assert report.state == State.BLOCKED


async def test_failed_release(tmp_path):
    env = setup(
        tmp_path,
        outcome=SandboxTestOutcome(1, 0, 1, 0),
    )

    report = await run(env)

    assert report.state == State.FAILED
    assert not report.successful


async def test_skipped_test_blocks_release(tmp_path):
    env = setup(
        tmp_path,
        outcome=SandboxTestOutcome(0, 1, 0, 0, 1),
    )

    assert not (await run(env)).successful


async def test_empty_test_result_rejected(tmp_path):
    env = setup(
        tmp_path,
        outcome=SandboxTestOutcome(0, 0, 0, 0),
    )

    assert (await run(env)).state == State.ERROR


async def test_invalid_outcome_rejected(tmp_path):
    env = setup(tmp_path, outcome={"passed": 10})

    assert (await run(env)).state == State.ERROR


async def test_release_timeout(tmp_path):
    env = setup(tmp_path, wait=True, timeout=0.05)

    assert (await run(env)).state == State.TIMEOUT


async def test_backend_error(tmp_path):
    env = setup(
        tmp_path,
        error=RuntimeError("Backend unavailable"),
    )

    assert (await run(env)).state == State.ERROR


async def test_cancellation_propagates(tmp_path):
    env = setup(tmp_path, wait=True)

    task = asyncio.create_task(run(env))

    await asyncio.wait_for(
        env.backend.entered.wait(),
        timeout=5,
    )

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
