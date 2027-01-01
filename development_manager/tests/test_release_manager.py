import asyncio
import sqlite3

from types import SimpleNamespace

import pytest

from development_manager.execution.release_manager import (
    ReleaseManager,
    ReleaseManagerError,
)

from development_manager.execution.release_validator import (
    ReleaseValidator,
    ReleaseValidationError,
)

from development_manager.execution.automatic_testing import (
    SandboxTestOutcome,
)

from development_manager.tests.test_release_testing import (
    setup,
    PATH,
)


def make_manager(tmp_path, **options):
    release = setup(tmp_path, **options)

    database = tmp_path / "releases.sqlite3"
    validator = ReleaseValidator(tmp_path / "releases")
    owner = object()
    access = {"enabled": True}

    def authorize(context):
        return access["enabled"] and context is owner

    manager = ReleaseManager(
        database,
        validator,
        release.service,
        owner_authorizer=authorize,
        create=True,
    )

    return SimpleNamespace(
        release=release,
        database=database,
        validator=validator,
        owner=owner,
        access=access,
        authorize=authorize,
        manager=manager,
    )


@pytest.fixture
def env(tmp_path):
    return make_manager(tmp_path)


async def register(env):
    return await env.manager.register(
        env.release.receipt,
        env.release.receipt.manifest_sha256,
        owner_context=env.owner,
    )


def reopen(env):
    return ReleaseManager(
        env.database,
        env.validator,
        env.release.service,
        owner_authorizer=env.authorize,
    )


def listed(env):
    return env.manager.list_releases(
        owner_context=env.owner,
    )


async def test_register_release(env):
    result = await register(env)

    assert result.release_id == env.release.receipt.manifest_sha256
    assert result.passed_tests == 1
    assert len(result.suite_digest) == 64


async def test_get_registered_release(env):
    result = await register(env)

    stored = env.manager.get_release(
        result.release_id,
        owner_context=env.owner,
    )

    assert stored == result


async def test_release_survives_restart(env):
    result = await register(env)

    restored = reopen(env)

    assert restored.get_release(
        result.release_id,
        owner_context=env.owner,
    ) == result


async def test_list_releases(env):
    assert listed(env) == ()

    result = await register(env)

    assert listed(env) == (result,)


async def test_failed_release_not_registered(tmp_path):
    env = make_manager(
        tmp_path,
        outcome=SandboxTestOutcome(1, 0, 1, 0),
    )

    with pytest.raises(ReleaseManagerError):
        await register(env)

    assert listed(env) == ()


async def test_backend_error_not_registered(tmp_path):
    env = make_manager(
        tmp_path,
        error=RuntimeError("Backend error"),
    )

    with pytest.raises(ReleaseManagerError):
        await register(env)

    assert listed(env) == ()


async def test_unauthorized_registration(env):
    with pytest.raises(ReleaseManagerError):
        await env.manager.register(
            env.release.receipt,
            env.release.receipt.manifest_sha256,
            owner_context=object(),
        )

    assert not env.release.backend.calls
    assert listed(env) == ()


async def test_wrong_digest_not_registered(env):
    with pytest.raises(ReleaseManagerError):
        await env.manager.register(
            env.release.receipt,
            "0" * 64,
            owner_context=env.owner,
        )

    assert listed(env) == ()


async def test_duplicate_release_blocked(env):
    result = await register(env)

    with pytest.raises(ReleaseManagerError):
        await register(env)

    assert listed(env) == (result,)


async def test_tampering_after_tests_blocked(env):
    original_run = env.release.backend.run_tests

    async def tamper(request, *, timeout_seconds):
        outcome = await original_run(
            request,
            timeout_seconds=timeout_seconds,
        )

        (env.release.receipt.directory / PATH).write_bytes(
            b"tampered = True\n"
        )

        return outcome

    env.release.backend.run_tests = tamper

    with pytest.raises(ReleaseValidationError):
        await register(env)

    assert listed(env) == ()


async def test_owner_revocation_blocks_registration(env):
    original_run = env.release.backend.run_tests

    async def revoke(request, *, timeout_seconds):
        outcome = await original_run(
            request,
            timeout_seconds=timeout_seconds,
        )

        env.access["enabled"] = False
        return outcome

    env.release.backend.run_tests = revoke

    with pytest.raises(ReleaseManagerError):
        await register(env)

    env.access["enabled"] = True

    assert listed(env) == ()


def test_existing_registry_not_overwritten(env):
    with pytest.raises(FileExistsError):
        ReleaseManager(
            env.database,
            env.validator,
            env.release.service,
            owner_authorizer=env.authorize,
            create=True,
        )


def test_missing_registry_not_created(env, tmp_path):
    missing = tmp_path / "missing.sqlite3"

    with pytest.raises(sqlite3.OperationalError):
        ReleaseManager(
            missing,
            env.validator,
            env.release.service,
            owner_authorizer=env.authorize,
        )

    assert not missing.exists()


def test_unauthorized_read_blocked(env):
    with pytest.raises(ReleaseManagerError):
        env.manager.list_releases(
            owner_context=object(),
        )

    with pytest.raises(ReleaseManagerError):
        env.manager.get_release(
            "a" * 64,
            owner_context=object(),
        )


def test_unknown_release(env):
    assert env.manager.get_release(
        "a" * 64,
        owner_context=env.owner,
    ) is None


async def test_cancelled_registration(tmp_path):
    env = make_manager(tmp_path, wait=True)

    task = asyncio.create_task(register(env))

    await asyncio.wait_for(
        env.release.backend.entered.wait(),
        timeout=5,
    )

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert listed(env) == ()
