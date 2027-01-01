import hashlib
import json

from dataclasses import replace
from types import SimpleNamespace

import pytest

from development_manager.execution.release_validator import (
    ReleaseValidator,
    ReleaseValidationError,
)

from development_manager.tests.test_controlled_workspace_export import env

from development_manager.tests.test_filesystem_apply_preflight import prepared

from development_manager.tests.test_versioned_filesystem_apply import (
    release,
    apply,
    UNCHANGED_PATH,
    UNCHANGED_CONTENT,
)

from development_manager.tests.test_sqlite_apply_backend import (
    PATH,
    SECOND,
    UPDATED,
)


@pytest.fixture
def candidate(release):
    receipt = apply(release)

    return SimpleNamespace(
        receipt=receipt,
        validator=ReleaseValidator(release.root),
        release=release,
    )


def validate(candidate):
    return candidate.validator.validate(
        candidate.receipt,
        candidate.receipt.manifest_sha256,
    )


def test_valid_release(candidate):
    result = validate(candidate)

    assert result.revision == candidate.receipt.revision
    assert result.transaction_id == candidate.receipt.transaction_id
    assert len(result.files) == 3


def test_verified_baseline(candidate):
    result = validate(candidate)

    assert result.as_baseline() == {
        PATH: UPDATED,
        SECOND: UPDATED,
        UNCHANGED_PATH: UNCHANGED_CONTENT,
    }


def test_verified_snapshot_independent_of_disk(candidate):
    result = validate(candidate)

    (candidate.receipt.directory / PATH).write_bytes(
        b"external modification\n"
    )

    assert result.as_baseline()[PATH] == UPDATED


def test_modified_file_blocked(candidate):
    (candidate.receipt.directory / PATH).write_bytes(
        b"tampered = True\n"
    )

    with pytest.raises(ReleaseValidationError):
        validate(candidate)


def test_missing_file_blocked(candidate):
    (candidate.receipt.directory / PATH).unlink()

    with pytest.raises(ReleaseValidationError):
        validate(candidate)


def test_modified_manifest_blocked(candidate):
    path = candidate.receipt.directory / "manifest.json"
    path.write_bytes(b"{}")

    with pytest.raises(ReleaseValidationError):
        validate(candidate)


def test_missing_manifest_blocked(candidate):
    (candidate.receipt.directory / "manifest.json").unlink()

    with pytest.raises(ReleaseValidationError):
        validate(candidate)


def test_unexpected_file_blocked(candidate):
    target = candidate.receipt.directory / "jarvis/extra.py"
    target.write_bytes(b"unexpected = True\n")

    with pytest.raises(ReleaseValidationError):
        validate(candidate)


def test_unexpected_directory_blocked(candidate):
    (candidate.receipt.directory / "unexpected").mkdir()

    with pytest.raises(ReleaseValidationError):
        validate(candidate)


def test_wrong_expected_digest(candidate):
    with pytest.raises(ReleaseValidationError):
        candidate.validator.validate(
            candidate.receipt,
            "0" * 64,
        )


def test_wrong_revision_blocked(candidate):
    receipt = replace(
        candidate.receipt,
        revision="0" * 64,
    )

    with pytest.raises(ReleaseValidationError):
        candidate.validator.validate(
            receipt,
            receipt.manifest_sha256,
        )


def test_foreign_directory_blocked(candidate):
    receipt = replace(
        candidate.receipt,
        directory=candidate.release.prepared.root,
    )

    with pytest.raises(ReleaseValidationError):
        candidate.validator.validate(
            receipt,
            receipt.manifest_sha256,
        )


def rewrite_manifest(candidate, modify):
    path = candidate.receipt.directory / "manifest.json"

    manifest = json.loads(path.read_bytes())
    modify(manifest)

    raw = json.dumps(
        manifest,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    path.write_bytes(raw)

    digest = hashlib.sha256(raw).hexdigest()

    return replace(
        candidate.receipt,
        manifest_sha256=digest,
    )


def test_duplicate_manifest_path_blocked(candidate):
    def modify(manifest):
        manifest["files"].append(manifest["files"][0])

    receipt = rewrite_manifest(candidate, modify)

    with pytest.raises(ReleaseValidationError):
        candidate.validator.validate(
            receipt,
            receipt.manifest_sha256,
        )


def test_unsupported_schema_blocked(candidate):
    receipt = rewrite_manifest(
        candidate,
        lambda manifest: manifest.update(schema=999),
    )

    with pytest.raises(ReleaseValidationError):
        candidate.validator.validate(
            receipt,
            receipt.manifest_sha256,
        )
