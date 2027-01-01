import hashlib
import json
import sqlite3

from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from development_manager.execution.controlled_workspace_export import (
    ControlledWorkspaceExport,
    WorkspaceExportError,
)

from development_manager.execution.sqlite_apply_backend import (
    SQLiteApplyBackend,
)

from development_manager.execution.controlled_apply import ApplyFile

from development_manager.execution.code_change_proposal import (
    ChangeOperation,
)

from development_manager.tests.test_sqlite_apply_backend import (
    transaction,
    REVISION,
    PATH,
    SECOND,
    ORIGINAL,
    UPDATED,
)


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "exports"
    root.mkdir()

    database = tmp_path / "workspace.sqlite3"

    backend = SQLiteApplyBackend(
        database,
        REVISION,
        {PATH: ORIGINAL, SECOND: ORIGINAL},
    )

    receipt = backend.commit(transaction(changes=(
        ApplyFile(
            PATH, ChangeOperation.MODIFY,
            ORIGINAL, UPDATED,
        ),
        ApplyFile(
            SECOND, ChangeOperation.MODIFY,
            ORIGINAL, UPDATED,
        ),
    )))

    owner = object()

    service = ControlledWorkspaceExport(
        backend,
        root,
        owner_authorizer=lambda context: context is owner,
    )

    plan = backend.get_rollback_plan(receipt.transaction_id)

    return SimpleNamespace(
        root=root,
        database=database,
        backend=backend,
        receipt=receipt,
        plan=plan,
        owner=owner,
        service=service,
    )


def export(env):
    return env.service.export(
        env.receipt.transaction_id,
        env.plan.digest,
        owner_context=env.owner,
    )


def test_export_writes_files(env):
    result = export(env)

    assert result.directory.parent == env.root
    assert (result.directory / PATH).read_bytes() == UPDATED


def test_export_multiple_files(env):
    result = export(env)

    assert (result.directory / PATH).read_bytes() == UPDATED
    assert (result.directory / SECOND).read_bytes() == UPDATED


def test_manifest_integrity(env):
    result = export(env)

    raw = (result.directory / "manifest.json").read_bytes()
    manifest = json.loads(raw)

    assert hashlib.sha256(raw).hexdigest() == result.manifest_sha256
    assert manifest["transaction_id"] == env.receipt.transaction_id
    assert manifest["revision"] == env.receipt.new_revision

    assert {
        item["path"]: item["sha256"]
        for item in manifest["files"]
    } == {
        PATH: hashlib.sha256(UPDATED).hexdigest(),
        SECOND: hashlib.sha256(UPDATED).hexdigest(),
    }


def test_unauthorized_export(env):
    with pytest.raises(WorkspaceExportError):
        env.service.export(
            env.receipt.transaction_id,
            env.plan.digest,
            owner_context=object(),
        )

    assert not list(env.root.iterdir())


def test_wrong_digest_blocked(env):
    with pytest.raises(WorkspaceExportError):
        env.service.export(
            env.receipt.transaction_id,
            "0" * 64,
            owner_context=env.owner,
        )

    assert not list(env.root.iterdir())


def test_unknown_transaction_blocked(env):
    with pytest.raises(WorkspaceExportError):
        env.service.export(
            uuid4().hex,
            env.plan.digest,
            owner_context=env.owner,
        )

    assert not list(env.root.iterdir())


def test_stale_revision_blocked(env):
    env.backend.commit(transaction(
        revision=env.receipt.new_revision,
        changes=(
            ApplyFile(
                PATH,
                ChangeOperation.MODIFY,
                UPDATED,
                b"value = 100\n",
            ),
        ),
    ))

    with pytest.raises(WorkspaceExportError):
        export(env)

    assert not list(env.root.iterdir())


def test_rolled_back_transaction_blocked(env):
    env.backend.rollback(env.plan)

    with pytest.raises(WorkspaceExportError):
        export(env)

    assert not list(env.root.iterdir())


def test_corrupted_content_blocked(env):
    with closing(sqlite3.connect(env.database)) as conn:
        with conn:
            conn.execute(
                "UPDATE files SET content = ? WHERE path = ?",
                (b"tampered = True\n", PATH),
            )

    with pytest.raises(WorkspaceExportError):
        export(env)

    assert not list(env.root.iterdir())


def test_existing_export_not_overwritten(env):
    first = export(env)

    (first.directory / PATH).write_bytes(b"existing content\n")

    second = export(env)

    assert first.directory != second.directory
    assert (first.directory / PATH).read_bytes() == b"existing content\n"
    assert (second.directory / PATH).read_bytes() == UPDATED


def test_incomplete_export_removed(env, monkeypatch):
    original_open = Path.open

    def broken_open(self, *args, **kwargs):
        if self.name == "second.py":
            raise OSError("Simulated disk failure")

        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", broken_open)

    with pytest.raises(OSError):
        export(env)

    assert not list(env.root.iterdir())
