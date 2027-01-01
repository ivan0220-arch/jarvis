import hashlib
from types import SimpleNamespace

import pytest

from development_manager.execution.release_activation import (
    ReleaseActivationService,
    ReleaseActivationError,
)
from development_manager.execution.release_manager import (
    ReleaseManager,
)
from development_manager.execution.release_validator import (
    ReleaseValidator,
    ReleaseValidationError,
    ReleaseFile,
    ValidatedRelease,
)


OWNER = object()
SUITE = "a" * 64
FIRST = "b" * 64
SECOND = "c" * 64


@pytest.fixture
def env(tmp_path, monkeypatch):
    records = {}
    validated = {}

    for release_id in (FIRST, SECOND):
        content = f"value = {release_id!r}\n".encode()

        records[release_id] = SimpleNamespace(
            suite_digest=SUITE,
            receipt=release_id,
        )

        validated[release_id] = ValidatedRelease(
            transaction_id="d" * 32,
            revision="e" * 40,
            manifest_sha256=release_id,
            preflight_digest="f" * 64,
            files=(
                ReleaseFile(
                    "jarvis/example.py",
                    hashlib.sha256(content).hexdigest(),
                    content,
                ),
            ),
        )

    def get_release(self, release_id, *, owner_context):
        assert owner_context is OWNER
        return records.get(release_id)

    def validate(self, receipt, expected_manifest_sha256):
        assert receipt == expected_manifest_sha256

        if receipt not in validated:
            raise ReleaseValidationError("Invalid release")

        return validated[receipt]

    monkeypatch.setattr(ReleaseManager, "get_release", get_release)
    monkeypatch.setattr(ReleaseValidator, "validate", validate)

    service = ReleaseActivationService(
        tmp_path / "activation.sqlite3",
        object.__new__(ReleaseManager),
        object.__new__(ReleaseValidator),
        required_suite_digest=SUITE,
        owner_authorizer=lambda context: context is OWNER,
        create=True,
    )

    return SimpleNamespace(
        service=service,
        records=records,
        validated=validated,
    )


def activate(env, release_id):
    plan = env.service.prepare(release_id, owner_context=OWNER)

    return env.service.activate(
        plan,
        plan.digest,
        owner_context=OWNER,
    )


def test_no_active_release(env):
    with pytest.raises(ReleaseActivationError):
        env.service.resolve_active(owner_context=OWNER)


def test_resolve_active_release(env):
    activate(env, FIRST)

    result = env.service.resolve_active(owner_context=OWNER)

    assert result.snapshot.active_release_id == FIRST
    assert result.snapshot.generation == 1
    assert result.release.manifest_sha256 == FIRST


def test_unauthorized_resolution(env):
    activate(env, FIRST)

    with pytest.raises(ReleaseActivationError):
        env.service.resolve_active(owner_context=object())


def test_changed_suite(env):
    activate(env, FIRST)

    env.records[FIRST].suite_digest = "0" * 64

    with pytest.raises(ReleaseActivationError):
        env.service.resolve_active(owner_context=OWNER)


def test_invalid_release(env):
    activate(env, FIRST)

    del env.validated[FIRST]

    with pytest.raises(ReleaseValidationError):
        env.service.resolve_active(owner_context=OWNER)


def test_missing_registration(env):
    activate(env, FIRST)

    del env.records[FIRST]

    with pytest.raises(ReleaseActivationError):
        env.service.resolve_active(owner_context=OWNER)


def test_resolve_after_activation(env):
    activate(env, FIRST)

    old = env.service.resolve_active(owner_context=OWNER)

    activate(env, SECOND)

    new = env.service.resolve_active(owner_context=OWNER)

    assert old.snapshot.generation == 1
    assert new.snapshot.generation == 2
    assert new.snapshot.previous_release_id == FIRST
    assert new.release.manifest_sha256 == SECOND


def test_resolve_after_rollback(env):
    activate(env, FIRST)
    activate(env, SECOND)

    plan = env.service.prepare_rollback(owner_context=OWNER)

    env.service.rollback(
        plan, plan.digest, owner_context=OWNER
    )

    result = env.service.resolve_active(owner_context=OWNER)

    assert result.snapshot.active_release_id == FIRST
    assert result.snapshot.previous_release_id is None
    assert result.snapshot.generation == 3
    assert result.release.manifest_sha256 == FIRST


def test_resolve_rollback_target(env):
    activate(env, FIRST)
    activate(env, SECOND)

    before = env.service.snapshot(owner_context=OWNER)
    plan = env.service.prepare_rollback(owner_context=OWNER)

    target = env.service.resolve_rollback_target(
        plan, owner_context=OWNER
    )

    assert target.release.manifest_sha256 == FIRST
    assert target.snapshot.active_release_id == FIRST
    assert target.snapshot.generation == before.generation + 1

    assert env.service.snapshot(owner_context=OWNER) == before


def test_rollback_target_without_previous(env):
    activate(env, FIRST)

    plan = env.service.prepare_rollback(owner_context=OWNER)

    with pytest.raises(ReleaseActivationError):
        env.service.resolve_rollback_target(
            plan, owner_context=OWNER
        )


def test_stale_rollback_target(env):
    activate(env, FIRST)
    activate(env, SECOND)

    plan = env.service.prepare_rollback(owner_context=OWNER)

    env.service.rollback(plan, plan.digest, owner_context=OWNER)

    with pytest.raises(ReleaseActivationError):
        env.service.resolve_rollback_target(
            plan, owner_context=OWNER
        )


def test_invalid_rollback_target(env):
    activate(env, FIRST)
    activate(env, SECOND)

    plan = env.service.prepare_rollback(owner_context=OWNER)

    del env.validated[FIRST]

    with pytest.raises(ReleaseValidationError):
        env.service.resolve_rollback_target(
            plan, owner_context=OWNER
        )

    assert env.service.snapshot(
        owner_context=OWNER
    ).active_release_id == SECOND


def test_unauthorized_rollback_target(env):
    activate(env, FIRST)
    activate(env, SECOND)

    plan = env.service.prepare_rollback(owner_context=OWNER)

    with pytest.raises(ReleaseActivationError):
        env.service.resolve_rollback_target(
            plan, owner_context=object()
        )
