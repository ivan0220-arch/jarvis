import os
import subprocess

from dataclasses import replace
from types import SimpleNamespace

import pytest

from development_manager.execution.filesystem_apply_preflight import (
    FilesystemApplyPreflight,
    FilesystemPreflightError,
)

from development_manager.execution.controlled_apply import ApplyFile

from development_manager.execution.code_change_proposal import (
    ChangeOperation,
)

from development_manager.tests.test_controlled_workspace_export import (
    env,
    export,
)

from development_manager.tests.test_sqlite_apply_backend import (
    transaction,
    PATH,
    SECOND,
    ORIGINAL,
    UPDATED,
)


@pytest.fixture
def prepared(env, tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()

    for path in (PATH, SECOND):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(ORIGINAL)

    service = FilesystemApplyPreflight(
        env.backend,
        root,
        env.root,
        owner_authorizer=lambda context: context is env.owner,
    )

    return SimpleNamespace(
        env=env,
        root=root,
        service=service,
        exported=export(env),
    )


def check(prepared):
    return prepared.service.check(
        prepared.exported,
        prepared.env.plan.digest,
        owner_context=prepared.env.owner,
    )


def test_valid_preflight(prepared):
    result = check(prepared)

    assert result.transaction_id == prepared.env.receipt.transaction_id
    assert len(result.files) == 2

    assert (prepared.root / PATH).read_bytes() == ORIGINAL
    assert (prepared.root / SECOND).read_bytes() == ORIGINAL


def test_plan_digest_stable(prepared):
    assert check(prepared).digest == check(prepared).digest


def test_unauthorized_preflight(prepared):
    with pytest.raises(FilesystemPreflightError):
        prepared.service.check(
            prepared.exported,
            prepared.env.plan.digest,
            owner_context=object(),
        )


def test_wrong_digest(prepared):
    with pytest.raises(FilesystemPreflightError):
        prepared.service.check(
            prepared.exported,
            "0" * 64,
            owner_context=prepared.env.owner,
        )


def test_original_modified(prepared):
    (prepared.root / PATH).write_bytes(b"external change\n")

    with pytest.raises(FilesystemPreflightError):
        check(prepared)


def test_original_missing(prepared):
    (prepared.root / PATH).unlink()

    with pytest.raises(FilesystemPreflightError):
        check(prepared)


def test_export_modified(prepared):
    (prepared.exported.directory / PATH).write_bytes(b"tampered\n")

    with pytest.raises(FilesystemPreflightError):
        check(prepared)


def test_manifest_modified(prepared):
    manifest = prepared.exported.directory / "manifest.json"
    manifest.write_bytes(b"{}")

    with pytest.raises(FilesystemPreflightError):
        check(prepared)


def test_foreign_export_directory(prepared):
    receipt = replace(
        prepared.exported,
        directory=prepared.root,
    )

    with pytest.raises(FilesystemPreflightError):
        prepared.service.check(
            receipt,
            prepared.env.plan.digest,
            owner_context=prepared.env.owner,
        )


def test_rollback_invalidates_preflight(prepared):
    prepared.env.backend.rollback(prepared.env.plan)

    with pytest.raises(FilesystemPreflightError):
        check(prepared)


def test_parent_file_collision(prepared):
    (prepared.root / PATH).unlink()
    (prepared.root / SECOND).unlink()

    parent = prepared.root / "jarvis"
    parent.rmdir()
    parent.write_bytes(b"not a directory")

    with pytest.raises(FilesystemPreflightError):
        check(prepared)


def test_linked_directory_blocked(prepared, tmp_path):
    link = prepared.root / "jarvis"
    outside = tmp_path / "outside"

    link.rename(outside)

    if os.name == "nt":
        result = subprocess.run(
            [
                "cmd.exe", "/d", "/c", "mklink",
                "/J", str(link), str(outside),
            ],
            capture_output=True,
            timeout=15,
        )

        if result.returncode != 0:
            pytest.skip("Cannot create Windows junction")
    else:
        link.symlink_to(outside, target_is_directory=True)

    try:
        with pytest.raises(FilesystemPreflightError):
            check(prepared)
    finally:
        if os.name == "nt":
            link.rmdir()
        else:
            link.unlink()


def test_overlapping_directories_blocked(prepared):
    with pytest.raises(FilesystemPreflightError):
        FilesystemApplyPreflight(
            prepared.env.backend,
            prepared.root,
            prepared.root,
            owner_authorizer=lambda context: True,
        )


def prepare_create(prepared):
    env = prepared.env
    target = "jarvis/new_feature.py"

    receipt = env.backend.commit(transaction(
        revision=env.receipt.new_revision,
        changes=(
            ApplyFile(
                target,
                ChangeOperation.CREATE,
                None,
                UPDATED,
            ),
        ),
    ))

    plan = env.backend.get_rollback_plan(receipt.transaction_id)

    exported = env.service.export(
        receipt.transaction_id,
        plan.digest,
        owner_context=env.owner,
    )

    return target, plan, exported


def test_create_new_file_allowed(prepared):
    target, plan, exported = prepare_create(prepared)

    result = prepared.service.check(
        exported,
        plan.digest,
        owner_context=prepared.env.owner,
    )

    assert result.files[0].path == target
    assert result.files[0].before_sha256 is None

    assert not (prepared.root / target).exists()


def test_create_existing_file_blocked(prepared):
    target, plan, exported = prepare_create(prepared)

    (prepared.root / target).write_bytes(b"existing file\n")

    with pytest.raises(FilesystemPreflightError):
        prepared.service.check(
            exported,
            plan.digest,
            owner_context=prepared.env.owner,
        )

    assert (prepared.root / target).read_bytes() == b"existing file\n"
