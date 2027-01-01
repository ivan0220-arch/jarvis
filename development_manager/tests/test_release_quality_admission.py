import sqlite3

from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

import pytest

from development_manager.execution.release_manager import (
    ReleaseManager,
    ReleaseManagerError,
)
from development_manager.execution.testing_release_admission import (
    ReleaseQualityAdmission,
    ReleaseAdmissionError,
)
from development_manager.tests.test_release_manager import make_manager
from development_manager.tests.test_testing_release_quality import (
    prepare, setup, env, performance_env,
)


@pytest.fixture
def secure(tmp_path, setup, performance_env):
    root = tmp_path / "release"
    root.mkdir()

    original = make_manager(root)
    receipt = original.release.receipt

    validated = original.validator.validate(
        receipt, receipt.manifest_sha256
    )

    data = prepare(
        setup, performance_env,
        extra_files=validated.as_baseline(),
    )

    admission = ReleaseQualityAdmission(**data)
    plan = admission.prepare(validated)

    database = tmp_path / "secure.sqlite3"

    manager = ReleaseManager(
        database,
        original.validator,
        original.release.service,
        owner_authorizer=original.authorize,
        create=True,
        require_quality=True,
    )

    return SimpleNamespace(
        original=original, manager=manager,
        database=database, receipt=receipt,
        validated=validated, admission=admission,
        plan=plan,
    )

async def register(secure):
    return await secure.manager.register(
        secure.receipt,
        secure.receipt.manifest_sha256,
        owner_context=secure.original.owner,
        quality_admission=secure.admission,
        expected_quality_digest=secure.plan.digest,
    )


async def test_secure_release(secure):
    result = await register(secure)

    assert result.release_id == secure.plan.manifest_sha256

    print("QUALITY CONTROLLED RELEASE OK")


async def test_missing_admission(secure):
    with pytest.raises(ReleaseManagerError):
        await secure.manager.register(
            secure.receipt,
            secure.receipt.manifest_sha256,
            owner_context=secure.original.owner,
        )


async def test_wrong_approval_digest(secure):
    with pytest.raises(ReleaseAdmissionError):
        await secure.manager.register(
            secure.receipt,
            secure.receipt.manifest_sha256,
            owner_context=secure.original.owner,
            quality_admission=secure.admission,
            expected_quality_digest="0" * 64,
        )


def test_changed_release(secure):
    files = secure.validated.files

    changed = replace(
        secure.validated,
        files=(
            replace(files[0], content=b"changed"),
        ) + files[1:],
    )

    with pytest.raises(ReleaseAdmissionError):
        secure.admission.prepare(changed)


def test_wrong_manifest(secure):
    altered = replace(
        secure.validated, manifest_sha256="0" * 64
    )

    with pytest.raises(ReleaseAdmissionError):
        secure.admission.verify(altered, secure.plan.digest)

def reopen(secure, require_quality=True):
    return ReleaseManager(
        secure.database,
        secure.original.validator,
        secure.original.release.service,
        owner_authorizer=secure.original.authorize,
        require_quality=require_quality,
    )


async def test_secure_restart(secure):
    result = await register(secure)
    restored = reopen(secure)

    assert restored.get_release(
        result.release_id,
        owner_context=secure.original.owner,
    ) == result


def test_downgrade_blocked(secure):
    with pytest.raises(ReleaseManagerError):
        reopen(secure, require_quality=False)


@pytest.mark.parametrize("sql", [
    "DELETE FROM release_quality_evidence",
    "UPDATE release_quality_evidence SET quality_digest = 'invalid'",
])
async def test_corrupted_evidence(secure, sql):
    await register(secure)

    with closing(sqlite3.connect(secure.database)) as conn:
        with conn:
            conn.execute(sql)

    with pytest.raises(ReleaseManagerError):
        reopen(secure)

import hashlib
import json
import shutil

from uuid import uuid4

from development_manager.execution.release_activation import (
    ReleaseActivationService,
    ReleaseActivationError,
)
from development_manager.tests.test_release_testing import PATH as RELEASE_PATH


def second_receipt(secure):
    original = secure.receipt

    directory = original.directory.parent / (
        "jarvis-release-" + uuid4().hex
    )

    shutil.copytree(original.directory, directory)

    content = b"def value():\n    return 42\n\n# second release\n"
    (directory / RELEASE_PATH).write_bytes(content)

    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())

    transaction_id = uuid4().hex
    revision = "d" * 64

    manifest["transaction_id"] = transaction_id
    manifest["revision"] = revision

    for item in manifest["files"]:
        if item["path"] == RELEASE_PATH:
            item["sha256"] = hashlib.sha256(content).hexdigest()

    raw = json.dumps(
        manifest, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")

    manifest_path.write_bytes(raw)

    return replace(
        original,
        transaction_id=transaction_id,
        revision=revision,
        directory=directory,
        manifest_sha256=hashlib.sha256(raw).hexdigest(),
    )

def make_activation(secure, tmp_path):
    return ReleaseActivationService(
        tmp_path / "activation.sqlite3",
        secure.manager,
        secure.original.validator,
        required_suite_digest=secure.original.release.service.suite_digest,
        owner_authorizer=secure.original.authorize,
        create=True,
    )


async def test_secure_rollback(
    secure, tmp_path, setup, performance_env
):
    owner = secure.original.owner
    first = await register(secure)
    activation = make_activation(secure, tmp_path)

    plan = activation.prepare(first.release_id, owner_context=owner)
    activation.activate(plan, plan.digest, owner_context=owner)

    receipt = second_receipt(secure)
    validated = secure.original.validator.validate(
        receipt, receipt.manifest_sha256
    )

    data = prepare(
        setup, performance_env,
        extra_files=validated.as_baseline(),
    )

    admission = ReleaseQualityAdmission(**data)
    approval = admission.prepare(validated)

    second = await secure.manager.register(
        receipt, receipt.manifest_sha256,
        owner_context=owner,
        quality_admission=admission,
        expected_quality_digest=approval.digest,
    )

    plan = activation.prepare(second.release_id, owner_context=owner)
    activation.activate(plan, plan.digest, owner_context=owner)

    assert activation.snapshot(owner_context=owner).active_release_id == second.release_id

    rollback = activation.prepare_rollback(owner_context=owner)
    activation.rollback(rollback, rollback.digest, owner_context=owner)

    assert activation.snapshot(owner_context=owner).active_release_id == first.release_id

    print("SECURE RELEASE ACTIVATION OK")
    print("QUALITY CONTROLLED ROLLBACK OK")

async def test_activation_missing_evidence(secure, tmp_path):
    result = await register(secure)
    activation = make_activation(secure, tmp_path)

    with closing(sqlite3.connect(secure.database)) as conn:
        with conn:
            conn.execute("DELETE FROM release_quality_evidence")

    with pytest.raises((ReleaseManagerError, ReleaseActivationError)):
        activation.prepare(
            result.release_id,
            owner_context=secure.original.owner,
        )


async def test_owner_required(secure):
    with pytest.raises(ReleaseManagerError):
        await secure.manager.register(
            secure.receipt,
            secure.receipt.manifest_sha256,
            owner_context=object(),
            quality_admission=secure.admission,
            expected_quality_digest=secure.plan.digest,
        )
