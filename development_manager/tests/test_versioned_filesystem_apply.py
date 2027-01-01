import hashlib
import json

from pathlib import Path
from types import SimpleNamespace

import pytest

from development_manager.execution.versioned_filesystem_apply import (
    VersionedFilesystemApply,
    FilesystemApplyError,
)

from development_manager.execution.filesystem_apply_preflight import (
    FilesystemPreflightError,
)

from development_manager.tests.test_filesystem_apply_preflight import (
    prepared,
    check,
    prepare_create,
)

from development_manager.tests.test_sqlite_apply_backend import (
    PATH,
    SECOND,
    ORIGINAL,
    UPDATED,
)


UNCHANGED_PATH = "jarvis/unchanged.py"
UNCHANGED_CONTENT = b"enabled = True\n"


@pytest.fixture
def release(prepared, tmp_path):
    releases = tmp_path / "releases"
    releases.mkdir()

    (prepared.root / UNCHANGED_PATH).write_bytes(
        UNCHANGED_CONTENT
    )

    service = VersionedFilesystemApply(
        prepared.service,
        releases,
    )

    return SimpleNamespace(
        prepared=prepared,
        root=releases,
        service=service,
        plan=check(prepared),
        baseline={
            PATH: ORIGINAL,
            SECOND: ORIGINAL,
            UNCHANGED_PATH: UNCHANGED_CONTENT,
        },
    )


def apply(release):
    p = release.prepared

    return release.service.apply(
        p.exported,
        p.env.plan.digest,
        release.plan.digest,
        owner_context=p.env.owner,
        baseline_files=release.baseline,
    )


def test_new_version_created(release):
    result = apply(release)

    assert result.directory.parent == release.root
    assert (result.directory / PATH).read_bytes() == UPDATED
    assert (result.directory / SECOND).read_bytes() == UPDATED


def test_unchanged_files_preserved(release):
    result = apply(release)

    assert (
        result.directory / UNCHANGED_PATH
    ).read_bytes() == UNCHANGED_CONTENT


def test_original_workspace_untouched(release):
    apply(release)

    root = release.prepared.root

    for path, content in release.baseline.items():
        assert (root / path).read_bytes() == content


def test_release_manifest(release):
    result = apply(release)

    raw = (result.directory / "manifest.json").read_bytes()
    manifest = json.loads(raw)

    assert hashlib.sha256(raw).hexdigest() == result.manifest_sha256
    assert manifest["preflight_digest"] == release.plan.digest
    assert len(manifest["files"]) == 3

    for item in manifest["files"]:
        data = (result.directory / item["path"]).read_bytes()

        assert hashlib.sha256(data).hexdigest() == item["sha256"]


def test_wrong_preflight_digest(release):
    p = release.prepared

    with pytest.raises(FilesystemApplyError):
        release.service.apply(
            p.exported,
            p.env.plan.digest,
            "0" * 64,
            owner_context=p.env.owner,
            baseline_files=release.baseline,
        )

    assert not list(release.root.iterdir())


def test_unauthorized_apply(release):
    p = release.prepared

    with pytest.raises(FilesystemPreflightError):
        release.service.apply(
            p.exported,
            p.env.plan.digest,
            release.plan.digest,
            owner_context=object(),
            baseline_files=release.baseline,
        )

    assert not list(release.root.iterdir())


def test_invalid_baseline(release):
    release.baseline[PATH] = b"wrong baseline\n"

    with pytest.raises(FilesystemApplyError):
        apply(release)

    assert not list(release.root.iterdir())


def test_missing_baseline_file(release):
    del release.baseline[PATH]

    with pytest.raises(FilesystemApplyError):
        apply(release)

    assert not list(release.root.iterdir())


def test_unchanged_file_modified_externally(release):
    (release.prepared.root / UNCHANGED_PATH).write_bytes(
        b"external modification\n"
    )

    with pytest.raises(FilesystemApplyError):
        apply(release)

    assert not list(release.root.iterdir())


def test_export_changed_after_approval(release):
    (release.prepared.exported.directory / PATH).write_bytes(
        b"tampered = True\n"
    )

    with pytest.raises(FilesystemPreflightError):
        apply(release)


def test_overlapping_release_directory(release):
    release.service = VersionedFilesystemApply(
        release.prepared.service,
        release.prepared.root,
    )

    with pytest.raises(FilesystemApplyError):
        apply(release)


def test_existing_release_preserved(release):
    first = apply(release)
    second = apply(release)

    assert first.directory != second.directory
    assert (first.directory / PATH).read_bytes() == UPDATED
    assert (second.directory / PATH).read_bytes() == UPDATED


def test_failed_release_removed(release, monkeypatch):
    original_open = Path.open

    def broken_open(self, *args, **kwargs):
        if self.name == "second.py" and args == ("xb",):
            raise OSError("Simulated disk failure")

        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", broken_open)

    with pytest.raises(OSError):
        apply(release)

    assert not list(release.root.iterdir())


def test_new_file_in_release(release):
    p = release.prepared

    for path in (PATH, SECOND):
        (p.root / path).write_bytes(UPDATED)
        release.baseline[path] = UPDATED

    target, plan, exported = prepare_create(p)

    preflight = p.service.check(
        exported,
        plan.digest,
        owner_context=p.env.owner,
    )

    result = release.service.apply(
        exported,
        plan.digest,
        preflight.digest,
        owner_context=p.env.owner,
        baseline_files=release.baseline,
    )

    assert (result.directory / target).read_bytes() == UPDATED

    assert not (p.root / target).exists()
from development_manager.tests.test_controlled_workspace_export import env
