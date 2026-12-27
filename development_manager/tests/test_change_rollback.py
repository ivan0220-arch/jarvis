from dataclasses import replace, FrozenInstanceError
from uuid import uuid4

import pytest

from development_manager.execution.code_change_proposal import ChangeOperation

from development_manager.execution.controlled_apply import (
    ApplyTransaction,
    ApplyFile,
    ApplyConflict,
)

from development_manager.execution.memory_apply_backend import MemoryApplyBackend

from development_manager.execution.change_rollback import (
    ControlledRollbackService,
    RollbackState as State,
)


REVISION = "a" * 40
PATH = "jarvis/example.py"
SECOND = "jarvis/second.py"
OWNER = object()


def commit_changes(backend, updates):
    snapshot = backend.snapshot(tuple(updates))

    transaction = ApplyTransaction(
        transaction_id=uuid4().hex,
        review_id=uuid4().hex,
        review_digest="a" * 64,
        proposal_digest="b" * 64,
        patch_digest="c" * 64,
        baseline_revision=snapshot.baseline_revision,
        changes=tuple(
            ApplyFile(
                path=item.path,
                operation=(
                    ChangeOperation.CREATE
                    if item.content is None
                    else ChangeOperation.MODIFY
                ),
                before=item.content,
                after=updates[item.path],
            )
            for item in snapshot.files
        ),
    )

    return transaction, backend.commit(transaction)


def prepare(files=None, updates=None, backend_class=MemoryApplyBackend):
    backend = backend_class(
        REVISION, {} if files is None else files
    )

    transaction, receipt = commit_changes(
        backend,
        {PATH: b"value = 42\n"} if updates is None else updates,
    )

    service = ControlledRollbackService(
        backend,
        owner_authorizer=lambda context: context is OWNER,
    )

    return backend, transaction, receipt, service


def read(backend, path=PATH):
    return backend.snapshot((path,)).files[0].content


def rollback(service, transaction):
    plan = service.inspect(transaction.transaction_id, owner_context=OWNER)
    assert plan is not None

    return service.rollback(
        transaction.transaction_id, plan.digest, owner_context=OWNER
    )


def test_rollback_created_file():
    backend, transaction, receipt, service = prepare()

    result = rollback(service, transaction)

    assert result.successful
    assert read(backend) is None
    assert result.receipt.new_revision != REVISION
    assert result.receipt.new_revision != receipt.new_revision


def test_restore_original_bytes():
    original = b"\xef\xbb\xbfvalue = 1\r\n"

    backend, transaction, _, service = prepare({PATH: original})

    assert rollback(service, transaction).successful
    assert read(backend) == original


def test_multiple_file_rollback():
    files = {PATH: b"value = 1\n", "jarvis/keep.py": b"pass\n"}
    updates = {PATH: b"value = 2\n", SECOND: b"value = 3\n"}

    backend, transaction, _, service = prepare(files, updates)

    assert rollback(service, transaction).successful
    assert read(backend) == b"value = 1\n"
    assert read(backend, SECOND) is None
    assert read(backend, "jarvis/keep.py") == b"pass\n"


def test_restore_empty_file():
    backend, transaction, _, service = prepare({PATH: b""})

    assert rollback(service, transaction).successful
    assert read(backend) == b""


def test_backend_unavailable():
    service = ControlledRollbackService(
        owner_authorizer=lambda context: context is OWNER
    )

    result = service.rollback("a" * 32, "b" * 64, owner_context=OWNER)

    assert result.state == State.UNAVAILABLE


def test_default_denies_without_authorizer():
    backend, transaction, _, _ = prepare()
    service = ControlledRollbackService(backend)

    assert service.inspect(transaction.transaction_id, owner_context=OWNER) is None

    result = service.rollback(
        transaction.transaction_id, "0" * 64, owner_context=OWNER
    )

    assert result.state == State.BLOCKED
    assert read(backend) == b"value = 42\n"


def test_non_owner_blocked():
    backend, transaction, _, service = prepare()
    plan = service.inspect(transaction.transaction_id, owner_context=OWNER)

    result = service.rollback(
        transaction.transaction_id, plan.digest, owner_context=object()
    )

    assert result.state == State.BLOCKED
    assert read(backend) == b"value = 42\n"


def test_authorizer_requires_boolean_true():
    backend, transaction, _, _ = prepare()

    service = ControlledRollbackService(
        backend, owner_authorizer=lambda context: 1
    )

    result = service.rollback(
        transaction.transaction_id, "0" * 64, owner_context=OWNER
    )

    assert result.state == State.BLOCKED


def test_authorizer_exception():
    backend, transaction, _, _ = prepare()

    def broken(context):
        raise RuntimeError("Authorization error")

    service = ControlledRollbackService(
        backend, owner_authorizer=broken
    )

    assert service.inspect(transaction.transaction_id, owner_context=OWNER) is None
    assert service.rollback(
        transaction.transaction_id, "0" * 64, owner_context=OWNER
    ).state == State.BLOCKED


def test_wrong_plan_digest():
    backend, transaction, _, service = prepare()

    result = service.rollback(
        transaction.transaction_id, "0" * 64, owner_context=OWNER
    )

    assert result.state == State.BLOCKED
    assert read(backend) == b"value = 42\n"


def test_unknown_transaction():
    _, _, _, service = prepare()

    assert service.rollback(
        "0" * 32, "0" * 64, owner_context=OWNER
    ).state == State.NOT_FOUND


@pytest.mark.parametrize("transaction_id", [
    None,
    "",
    "../outside",
    "g" * 32,
])
def test_invalid_transaction_id(transaction_id):
    _, _, _, service = prepare()

    assert service.rollback(
        transaction_id, "0" * 64, owner_context=OWNER
    ).state == State.BLOCKED


def test_repeated_rollback():
    _, transaction, _, service = prepare()

    assert rollback(service, transaction).successful
    assert rollback(service, transaction).state == State.CONFLICT


def test_later_revision_blocks_rollback():
    backend, transaction, _, service = prepare()

    commit_changes(backend, {SECOND: b"value = 99\n"})

    assert rollback(service, transaction).state == State.CONFLICT
    assert read(backend) == b"value = 42\n"
    assert read(backend, SECOND) == b"value = 99\n"


def test_changed_content_blocks_rollback():
    backend, transaction, _, service = prepare()

    backend._files[PATH] = b"value = 99\n"

    assert rollback(service, transaction).state == State.CONFLICT
    assert read(backend) == b"value = 99\n"


def test_atomic_rollback_failure():
    files = {PATH: b"value = 1\n", SECOND: b"value = 2\n"}
    updates = {PATH: b"value = 3\n", SECOND: b"value = 4\n"}

    backend, transaction, _, service = prepare(files, updates)

    backend._files[SECOND] = b"unexpected\n"

    assert rollback(service, transaction).state == State.CONFLICT
    assert read(backend) == b"value = 3\n"
    assert read(backend, SECOND) == b"unexpected\n"


def test_forged_rollback_plan():
    backend, transaction, _, service = prepare()

    plan = service.inspect(transaction.transaction_id, owner_context=OWNER)
    forged = replace(plan, review_digest="0" * 64)

    with pytest.raises(ApplyConflict):
        backend.rollback(forged)

    assert read(backend) == b"value = 42\n"


def test_plan_immutable():
    _, transaction, _, service = prepare()
    plan = service.inspect(transaction.transaction_id, owner_context=OWNER)

    with pytest.raises(FrozenInstanceError):
        plan.transaction_id = "modified"


def test_plan_does_not_expose_source():
    marker = b"private-source-marker"

    _, transaction, _, service = prepare(
        updates={PATH: marker}
    )

    plan = service.inspect(transaction.transaction_id, owner_context=OWNER)

    assert len(plan.digest) == 64
    assert plan.digest == plan.digest
    assert marker.decode() not in repr(plan)


def test_real_files_not_changed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    target = tmp_path / PATH
    target.parent.mkdir()
    target.write_bytes(b"untouched\n")

    _, transaction, _, service = prepare()

    assert rollback(service, transaction).successful
    assert target.read_bytes() == b"untouched\n"


class BrokenRollbackBackend(MemoryApplyBackend):
    def rollback(self, plan):
        raise RuntimeError("Storage failure")


def test_backend_failure():
    backend, transaction, _, service = prepare(
        backend_class=BrokenRollbackBackend
    )

    assert rollback(service, transaction).state == State.ERROR
    assert read(backend) == b"value = 42\n"


class InvalidPlanBackend(MemoryApplyBackend):
    def get_rollback_plan(self, transaction_id):
        return object()


def test_invalid_backend_plan():
    _, transaction, _, service = prepare(
        backend_class=InvalidPlanBackend
    )

    assert service.inspect(transaction.transaction_id, owner_context=OWNER) is None

    assert service.rollback(
        transaction.transaction_id, "0" * 64, owner_context=OWNER
    ).state == State.BLOCKED


class WrongTransactionBackend(MemoryApplyBackend):
    def get_rollback_plan(self, transaction_id):
        plan = super().get_rollback_plan(transaction_id)
        return replace(plan, transaction_id="f" * 32)


def test_wrong_transaction_plan():
    _, transaction, _, service = prepare(
        backend_class=WrongTransactionBackend
    )

    assert service.rollback(
        transaction.transaction_id, "0" * 64, owner_context=OWNER
    ).state == State.BLOCKED


@pytest.mark.parametrize("field,value", [
    ("transaction_id", "invalid"),
    ("previous_revision", "b" * 40),
    ("new_revision", REVISION),
    ("rollback_id", "invalid"),
    ("restored_files", ()),
])
def test_invalid_rollback_receipt(field, value):
    class BadReceiptBackend(MemoryApplyBackend):
        def rollback(self, plan):
            receipt = super().rollback(plan)
            return replace(receipt, **{field: value})

    _, transaction, _, service = prepare(
        backend_class=BadReceiptBackend
    )

    result = rollback(service, transaction)

    assert result.state == State.ERROR
    assert not result.successful


def test_invalid_backend():
    with pytest.raises(TypeError):
        ControlledRollbackService(object())


def test_invalid_authorizer():
    with pytest.raises(TypeError):
        ControlledRollbackService(owner_authorizer=True)


def test_recovery_journal_preserved():
    backend, transaction, _, service = prepare()

    result = rollback(service, transaction)

    assert result.successful
    assert transaction.transaction_id in backend._journal
    assert backend._rollbacks[transaction.transaction_id] == result.receipt


class BrokenPlanBackend(MemoryApplyBackend):
    def get_rollback_plan(self, transaction_id):
        raise RuntimeError("Journal unavailable")


def test_plan_read_failure():
    _, transaction, _, service = prepare(
        backend_class=BrokenPlanBackend
    )

    assert service.inspect(transaction.transaction_id, owner_context=OWNER) is None

    assert service.rollback(
        transaction.transaction_id, "0" * 64, owner_context=OWNER
    ).state == State.ERROR
