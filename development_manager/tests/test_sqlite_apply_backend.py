import sqlite3

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from uuid import uuid4

import pytest

from development_manager.execution.sqlite_apply_backend import (
    SQLiteApplyBackend,
)

from development_manager.execution.controlled_apply import (
    ApplyTransaction,
    ApplyFile,
    ApplyConflict,
)

from development_manager.execution.code_change_proposal import (
    ChangeOperation,
)

from development_manager.execution.change_rollback import (
    ControlledRollbackService,
    RollbackState,
)


REVISION = "a" * 40
PATH = "jarvis/example.py"
SECOND = "jarvis/second.py"

ORIGINAL = b"value = 1\n"
UPDATED = b"value = 42\n"


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "workspace.sqlite3"

    backend = SQLiteApplyBackend(
        path,
        REVISION,
        {
            PATH: ORIGINAL,
            SECOND: ORIGINAL,
        },
    )

    return path, backend


def transaction(revision=REVISION, changes=None):
    if changes is None:
        changes = (
            ApplyFile(
                PATH,
                ChangeOperation.MODIFY,
                ORIGINAL,
                UPDATED,
            ),
        )

    return ApplyTransaction(
        transaction_id=uuid4().hex,
        review_id=uuid4().hex,
        review_digest="b" * 64,
        proposal_digest="c" * 64,
        patch_digest="d" * 64,
        baseline_revision=revision,
        changes=changes,
    )


def content(backend, path=PATH):
    return backend.snapshot((path,)).files[0].content


def test_initial_snapshot(database):
    _, backend = database

    assert content(backend) == ORIGINAL
    assert backend.snapshot((PATH,)).baseline_revision == REVISION


def test_commit_persists_after_reopen(database):
    path, backend = database

    receipt = backend.commit(transaction())

    reopened = SQLiteApplyBackend(path)

    assert content(reopened) == UPDATED
    assert reopened.snapshot((PATH,)).baseline_revision == receipt.new_revision


def test_rollback_plan_survives_restart(database):
    path, backend = database

    receipt = backend.commit(transaction())
    plan = backend.get_rollback_plan(receipt.transaction_id)

    reopened = SQLiteApplyBackend(path)

    assert plan is not None
    assert reopened.get_rollback_plan(receipt.transaction_id) == plan


def test_rollback_after_reopen(database):
    path, backend = database

    receipt = backend.commit(transaction())
    reopened = SQLiteApplyBackend(path)

    plan = reopened.get_rollback_plan(receipt.transaction_id)
    rollback = reopened.rollback(plan)

    restored = SQLiteApplyBackend(path)

    assert content(restored) == ORIGINAL
    assert restored.snapshot((PATH,)).baseline_revision == rollback.new_revision
    assert rollback.new_revision != REVISION


def test_duplicate_transaction_blocked(database):
    path, backend = database

    tx = transaction()
    receipt = backend.commit(tx)

    repeated = replace(
        tx,
        baseline_revision=receipt.new_revision,
        changes=(
            ApplyFile(
                PATH,
                ChangeOperation.MODIFY,
                UPDATED,
                b"value = 99\n",
            ),
        ),
    )

    reopened = SQLiteApplyBackend(path)

    with pytest.raises(ApplyConflict):
        reopened.commit(repeated)

    assert content(reopened) == UPDATED


def test_duplicate_rollback_blocked(database):
    path, backend = database

    receipt = backend.commit(transaction())
    plan = backend.get_rollback_plan(receipt.transaction_id)

    backend.rollback(plan)

    reopened = SQLiteApplyBackend(path)

    with pytest.raises(ApplyConflict):
        reopened.rollback(plan)


def test_stale_revision_blocked(database):
    path, backend = database

    backend.commit(transaction())

    reopened = SQLiteApplyBackend(path)

    with pytest.raises(ApplyConflict):
        reopened.commit(transaction())

    assert content(reopened) == UPDATED


def test_create_and_rollback(database):
    path, backend = database

    target = "jarvis/new_module.py"

    receipt = backend.commit(transaction(changes=(
        ApplyFile(
            target,
            ChangeOperation.CREATE,
            None,
            UPDATED,
        ),
    )))

    reopened = SQLiteApplyBackend(path)

    assert content(reopened, target) == UPDATED

    reopened.rollback(
        reopened.get_rollback_plan(receipt.transaction_id)
    )

    assert content(SQLiteApplyBackend(path), target) is None


def test_database_cannot_be_overwritten(database):
    path, backend = database

    backend.commit(transaction())

    with pytest.raises(FileExistsError):
        SQLiteApplyBackend(path, REVISION, {PATH: ORIGINAL})

    assert content(SQLiteApplyBackend(path)) == UPDATED


def test_missing_database_not_created(tmp_path):
    path = tmp_path / "missing.sqlite3"

    with pytest.raises(sqlite3.OperationalError):
        SQLiteApplyBackend(path)

    assert not path.exists()


def test_concurrent_commits(database):
    path, backend = database

    def execute():
        try:
            SQLiteApplyBackend(path).commit(transaction())
            return "applied"
        except ApplyConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: execute(), range(2)))

    assert sorted(results) == ["applied", "conflict"]
    assert content(backend) == UPDATED


def test_commit_is_atomic(database):
    path, backend = database

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("""
                CREATE TRIGGER reject_update
                BEFORE UPDATE ON files
                WHEN NEW.path = 'jarvis/second.py'
                BEGIN
                    SELECT RAISE(ABORT, 'Simulated failure');
                END
            """)

    tx = transaction(changes=(
        ApplyFile(PATH, ChangeOperation.MODIFY, ORIGINAL, UPDATED),
        ApplyFile(SECOND, ChangeOperation.MODIFY, ORIGINAL, UPDATED),
    ))

    with pytest.raises(sqlite3.IntegrityError):
        backend.commit(tx)

    reopened = SQLiteApplyBackend(path)

    assert content(reopened) == ORIGINAL
    assert content(reopened, SECOND) == ORIGINAL
    assert reopened.snapshot((PATH,)).baseline_revision == REVISION
    assert reopened.get_rollback_plan(tx.transaction_id) is None


def test_rollback_requires_owner(database):
    path, backend = database

    receipt = backend.commit(transaction())
    reopened = SQLiteApplyBackend(path)

    owner = object()

    service = ControlledRollbackService(
        reopened,
        owner_authorizer=lambda context: context is owner,
    )

    plan = reopened.get_rollback_plan(receipt.transaction_id)

    denied = service.rollback(
        receipt.transaction_id,
        plan.digest,
        owner_context=object(),
    )

    assert denied.state == RollbackState.BLOCKED
    assert content(reopened) == UPDATED

    granted = service.rollback(
        receipt.transaction_id,
        plan.digest,
        owner_context=owner,
    )

    assert granted.successful
    assert content(reopened) == ORIGINAL


def test_stale_rollback_blocked(database):
    path, backend = database

    first = backend.commit(transaction())
    plan = backend.get_rollback_plan(first.transaction_id)

    backend.commit(transaction(
        revision=first.new_revision,
        changes=(
            ApplyFile(
                PATH,
                ChangeOperation.MODIFY,
                UPDATED,
                b"value = 99\n",
            ),
        ),
    ))

    reopened = SQLiteApplyBackend(path)

    with pytest.raises(ApplyConflict):
        reopened.rollback(plan)

    assert content(reopened) == b"value = 99\n"


def run_worker(path, mode):
    import subprocess
    import sys

    from pathlib import Path
    from textwrap import dedent

    script = dedent("""
        import os
        import sys

        from contextlib import contextmanager

        from development_manager.execution.sqlite_apply_backend import (
            SQLiteApplyBackend,
        )

        from development_manager.tests.test_sqlite_apply_backend import (
            transaction,
        )

        class CrashBackend(SQLiteApplyBackend):
            @contextmanager
            def _transaction(
                self, *, write=False, initialize=False
            ):
                with super()._transaction(
                    write=write,
                    initialize=initialize,
                ) as conn:
                    yield conn

                    if write:
                        os._exit(91)

        path, mode = sys.argv[1:3]

        if mode == "commit":
            backend = SQLiteApplyBackend(path)
            backend.commit(transaction())
            os._exit(0)

        if mode == "crash_commit":
            backend = CrashBackend(path)
            backend.commit(transaction())

        if mode == "crash_rollback":
            backend = CrashBackend(path)
            plan = backend.get_rollback_plan(sys.argv[3])
            backend.rollback(plan)
    """)

    arguments = (
        list(mode) if isinstance(mode, tuple) else [mode]
    )

    return subprocess.run(
        [sys.executable, "-c", script, str(path), *arguments],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_committed_data_survives_process_exit(database):
    path, _ = database

    result = run_worker(path, "commit")

    assert result.returncode == 0, result.stderr

    reopened = SQLiteApplyBackend(path)

    assert content(reopened) == UPDATED
    assert reopened.snapshot((PATH,)).baseline_revision != REVISION


def test_recovery_after_interrupted_commit(database):
    path, _ = database

    result = run_worker(path, "crash_commit")

    assert result.returncode == 91, result.stderr

    reopened = SQLiteApplyBackend(path)

    assert content(reopened) == ORIGINAL
    assert reopened.snapshot((PATH,)).baseline_revision == REVISION

    receipt = reopened.commit(transaction())

    assert receipt.new_revision != REVISION
    assert content(reopened) == UPDATED


def test_recovery_after_interrupted_rollback(database):
    path, backend = database

    receipt = backend.commit(transaction())
    plan = backend.get_rollback_plan(receipt.transaction_id)

    result = run_worker(
        path,
        ("crash_rollback", receipt.transaction_id),
    )

    assert result.returncode == 91, result.stderr

    reopened = SQLiteApplyBackend(path)

    assert content(reopened) == UPDATED
    assert reopened.snapshot((PATH,)).baseline_revision == receipt.new_revision
    assert reopened.get_rollback_plan(receipt.transaction_id) == plan

    reopened.rollback(plan)

    assert content(SQLiteApplyBackend(path)) == ORIGINAL
