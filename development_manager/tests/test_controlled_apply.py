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
)

from development_manager.execution.change_review import ChangeReviewService
from development_manager.execution.change_owner_approval import ChangeOwnerApproval

from development_manager.execution.controlled_apply import (
    ControlledApplyService,
    ApplyState as State,
    ApplySnapshot,
    ApplyConflict,
)

from development_manager.execution.memory_apply_backend import MemoryApplyBackend


REVISION = "a" * 40
PATH = "jarvis/example.py"
SECOND = "jarvis/second.py"
OWNER = object()


class ProbeBackend(SandboxTestBackend):
    async def run_tests(self, request, *, timeout_seconds):
        return SandboxTestOutcome(0, 10, 0, 0)


async def prepare(files=None, updates=None, clock=None):
    files = {} if files is None else files
    updates = {PATH: "value = 42\n"} if updates is None else updates

    originals = {path: files.get(path) for path in updates}

    proposal = CodeChangeProposal(
        task_id="TEST-APPLY",
        summary="Controlled apply test",
        changes=tuple(
            ProposedFileChange(
                path=path,
                operation=(
                    ChangeOperation.CREATE
                    if originals[path] is None
                    else ChangeOperation.MODIFY
                ),
                content=content,
                base_sha256=(
                    hashlib.sha256(originals[path]).hexdigest()
                    if originals[path] is not None
                    else None
                ),
            )
            for path, content in updates.items()
        ),
    )

    reviews = ChangeReviewService(
        AutomaticTestingService(ProbeBackend())
    )

    report = await reviews.review(
        proposal,
        originals,
        PatchBuilder().build(proposal, originals),
        baseline_revision=REVISION,
    )

    options = {} if clock is None else {"clock": clock}

    gate = ChangeOwnerApproval(
        reviews,
        owner_authorizer=lambda context: context is OWNER,
        **options,
    )

    task = asyncio.create_task(
        gate.request_approval(report.review_id, report.digest)
    )

    for _ in range(100):
        if gate.list_pending():
            break

        await asyncio.sleep(0)

    pending = gate.list_pending()[0]

    assert gate.decide(
        pending.review_id,
        pending.request_id,
        pending.review_digest,
        owner_context=OWNER,
        grant=True,
    )

    permit = await task
    assert permit is not None

    return proposal, gate, permit, reviews


def read(backend, path=PATH):
    return backend.snapshot((path,)).files[0].content


async def test_create_file():
    proposal, gate, permit, _ = await prepare()
    backend = MemoryApplyBackend(REVISION, {})

    result = ControlledApplyService(gate, backend).apply(proposal, permit)

    assert result.successful
    assert read(backend) == b"value = 42\n"
    assert result.receipt.new_revision != REVISION


async def test_modify_and_backup_original():
    files = {PATH: b"value = 1\n"}
    proposal, gate, permit, _ = await prepare(files)
    backend = MemoryApplyBackend(REVISION, files)

    result = ControlledApplyService(gate, backend).apply(proposal, permit)

    assert result.successful
    assert read(backend) == b"value = 42\n"

    transaction, receipt = backend._journal[result.transaction_id]

    assert transaction.changes[0].before == b"value = 1\n"
    assert transaction.changes[0].after == b"value = 42\n"


async def test_multiple_changes():
    files = {PATH: b"value = 1\n", "jarvis/keep.py": b"pass\n"}
    updates = {PATH: "value = 42\n", SECOND: "value = 2\n"}

    proposal, gate, permit, _ = await prepare(files, updates)
    backend = MemoryApplyBackend(REVISION, files)

    result = ControlledApplyService(gate, backend).apply(proposal, permit)

    assert result.successful
    assert read(backend) == b"value = 42\n"
    assert read(backend, SECOND) == b"value = 2\n"
    assert read(backend, "jarvis/keep.py") == b"pass\n"


async def test_no_backend():
    proposal, gate, permit, _ = await prepare()

    result = ControlledApplyService(gate).apply(proposal, permit)

    assert result.state == State.UNAVAILABLE

    backend = MemoryApplyBackend(REVISION, {})
    assert ControlledApplyService(gate, backend).apply(proposal, permit).successful


async def test_missing_permit():
    proposal, gate, _, _ = await prepare()
    backend = MemoryApplyBackend(REVISION, {})

    assert ControlledApplyService(gate, backend).apply(proposal, None).state == State.BLOCKED
    assert read(backend) is None


async def test_forged_permit():
    proposal, gate, permit, _ = await prepare()
    backend = MemoryApplyBackend(REVISION, {})

    forged = replace(permit, permit_id="0" * 32)

    assert ControlledApplyService(gate, backend).apply(proposal, forged).state == State.BLOCKED
    assert read(backend) is None


async def test_modified_proposal():
    proposal, gate, permit, _ = await prepare()
    backend = MemoryApplyBackend(REVISION, {})

    modified = replace(proposal, summary="Modified proposal")

    assert ControlledApplyService(gate, backend).apply(modified, permit).state == State.BLOCKED


async def test_baseline_conflict():
    proposal, gate, permit, _ = await prepare()
    backend = MemoryApplyBackend("b" * 40, {})

    assert ControlledApplyService(gate, backend).apply(proposal, permit).state == State.CONFLICT


async def test_stale_original():
    proposal, gate, permit, _ = await prepare({PATH: b"value = 1\n"})
    backend = MemoryApplyBackend(REVISION, {PATH: b"value = 9\n"})

    assert ControlledApplyService(gate, backend).apply(proposal, permit).state == State.CONFLICT
    assert read(backend) == b"value = 9\n"


async def test_create_collision():
    proposal, gate, permit, _ = await prepare()
    backend = MemoryApplyBackend(REVISION, {PATH: b"existing\n"})

    assert ControlledApplyService(gate, backend).apply(proposal, permit).state == State.CONFLICT


async def test_replay_blocked():
    proposal, gate, permit, _ = await prepare()

    first = MemoryApplyBackend(REVISION, {})
    second = MemoryApplyBackend(REVISION, {})

    assert ControlledApplyService(gate, first).apply(proposal, permit).successful
    assert ControlledApplyService(gate, second).apply(proposal, permit).state == State.BLOCKED
    assert read(second) is None


async def test_removed_review_blocks_apply():
    proposal, gate, permit, reviews = await prepare()
    backend = MemoryApplyBackend(REVISION, {})

    reviews.remove(permit.review_id)

    assert ControlledApplyService(gate, backend).apply(proposal, permit).state == State.BLOCKED


async def test_expired_permit():
    now = [100.0]
    proposal, gate, permit, _ = await prepare(clock=lambda: now[0])

    now[0] = permit.expires_at

    backend = MemoryApplyBackend(REVISION, {})

    assert ControlledApplyService(gate, backend).apply(proposal, permit).state == State.BLOCKED


async def test_real_project_unchanged(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    target = tmp_path / PATH
    target.parent.mkdir()
    target.write_bytes(b"value = 1\n")

    files = {PATH: b"value = 1\n"}
    proposal, gate, permit, _ = await prepare(files)
    backend = MemoryApplyBackend(REVISION, files)

    assert ControlledApplyService(gate, backend).apply(proposal, permit).successful
    assert read(backend) == b"value = 42\n"
    assert target.read_bytes() == b"value = 1\n"


class InvalidSnapshotBackend(MemoryApplyBackend):
    def snapshot(self, paths):
        return object()


async def test_invalid_snapshot():
    proposal, gate, permit, _ = await prepare()
    backend = InvalidSnapshotBackend(REVISION, {})

    assert ControlledApplyService(gate, backend).apply(proposal, permit).state == State.ERROR


class EmptySnapshotBackend(MemoryApplyBackend):
    def snapshot(self, paths):
        return ApplySnapshot(REVISION, ())


async def test_missing_snapshot_files():
    proposal, gate, permit, _ = await prepare()
    backend = EmptySnapshotBackend(REVISION, {})

    assert ControlledApplyService(gate, backend).apply(proposal, permit).state == State.ERROR


class DuplicateSnapshotBackend(MemoryApplyBackend):
    def snapshot(self, paths):
        snapshot = super().snapshot(paths)
        return replace(snapshot, files=(snapshot.files[0],) * 2)


async def test_duplicate_snapshot_paths():
    proposal, gate, permit, _ = await prepare(
        updates={PATH: "value = 1\n", SECOND: "value = 2\n"}
    )

    backend = DuplicateSnapshotBackend(REVISION, {})

    assert ControlledApplyService(gate, backend).apply(proposal, permit).state == State.CONFLICT


class ConflictBackend(MemoryApplyBackend):
    def commit(self, transaction):
        raise ApplyConflict("Concurrent change")


class BrokenBackend(MemoryApplyBackend):
    def commit(self, transaction):
        raise RuntimeError("Internal storage error")


async def test_commit_conflict():
    proposal, gate, permit, _ = await prepare()
    backend = ConflictBackend(REVISION, {})

    service = ControlledApplyService(gate, backend)

    assert service.apply(proposal, permit).state == State.CONFLICT
    assert service.apply(proposal, permit).state == State.BLOCKED
    assert read(backend) is None


async def test_commit_failure():
    proposal, gate, permit, _ = await prepare()
    backend = BrokenBackend(REVISION, {})

    service = ControlledApplyService(gate, backend)

    assert service.apply(proposal, permit).state == State.ERROR
    assert service.apply(proposal, permit).state == State.BLOCKED


class SecondFileConflictBackend(MemoryApplyBackend):
    def commit(self, transaction):
        last = replace(transaction.changes[-1], before=b"stale")

        return super().commit(
            replace(
                transaction,
                changes=(*transaction.changes[:-1], last),
            )
        )


async def test_atomic_multiple_file_failure():
    files = {PATH: b"value = 1\n", SECOND: b"value = 2\n"}
    updates = {PATH: "value = 3\n", SECOND: "value = 4\n"}

    proposal, gate, permit, _ = await prepare(files, updates)
    backend = SecondFileConflictBackend(REVISION, files)

    result = ControlledApplyService(gate, backend).apply(proposal, permit)

    assert result.state == State.CONFLICT
    assert read(backend) == b"value = 1\n"
    assert read(backend, SECOND) == b"value = 2\n"


async def test_case_collision():
    files = {"jarvis/Example.py": b"pass\n"}

    proposal, gate, permit, _ = await prepare(files)
    backend = MemoryApplyBackend(REVISION, files)

    assert ControlledApplyService(gate, backend).apply(proposal, permit).state == State.ERROR
    assert read(backend, "jarvis/Example.py") == b"pass\n"
    assert read(backend) is None


@pytest.mark.parametrize("field,value", [
    ("transaction_id", "invalid"),
    ("baseline_revision", "b" * 40),
    ("new_revision", REVISION),
    ("file_hashes", ()),
])
async def test_invalid_receipt(field, value):
    class InvalidReceiptBackend(MemoryApplyBackend):
        def commit(self, transaction):
            receipt = super().commit(transaction)
            return replace(receipt, **{field: value})

    proposal, gate, permit, _ = await prepare()
    backend = InvalidReceiptBackend(REVISION, {})

    result = ControlledApplyService(gate, backend).apply(proposal, permit)

    assert result.state == State.ERROR
    assert result.transaction_id is not None
    assert not result.successful


@pytest.mark.parametrize("path", [
    "../outside.py",
    "jarvis/.env",
    "jarvis/CON.py",
    "jarvis/storage/private.py",
])
def test_invalid_workspace_paths(path):
    with pytest.raises(ValueError):
        MemoryApplyBackend(REVISION, {path: b"pass\n"})


def test_duplicate_initial_paths():
    with pytest.raises(ValueError):
        MemoryApplyBackend(
            REVISION,
            {
                "jarvis/Example.py": b"pass\n",
                "jarvis/example.py": b"pass\n",
            },
        )


def test_invalid_initial_content():
    with pytest.raises(ValueError):
        MemoryApplyBackend(REVISION, {PATH: "not bytes"})


def test_invalid_initial_revision():
    with pytest.raises(ValueError):
        MemoryApplyBackend("invalid", {})


def test_invalid_approval_service():
    with pytest.raises(TypeError):
        ControlledApplyService(object())


async def test_invalid_apply_backend():
    _, gate, _, _ = await prepare()

    with pytest.raises(TypeError):
        ControlledApplyService(gate, object())
