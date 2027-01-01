import hashlib
import json
import shutil
import sqlite3

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from uuid import uuid4

import pytest

from development_manager.execution.release_activation import (
    ReleaseActivationService,
    ReleaseActivationError,
)

from development_manager.execution.release_validator import (
    ReleaseValidationError,
)

from development_manager.tests.test_release_manager import (
    make_manager,
    register,
)

from development_manager.tests.test_release_testing import PATH


@pytest.fixture
async def env(tmp_path):
    env = make_manager(tmp_path)
    env.first = await register(env)

    env.activation_db = tmp_path / "activation.sqlite3"

    env.activation = ReleaseActivationService(
        env.activation_db,
        env.manager,
        env.validator,
        required_suite_digest=env.release.service.suite_digest,
        owner_authorizer=env.authorize,
        create=True,
    )

    return env


def reopen(env, suite_digest=None):
    return ReleaseActivationService(
        env.activation_db,
        env.manager,
        env.validator,
        required_suite_digest=(
            env.release.service.suite_digest
            if suite_digest is None else suite_digest
        ),
        owner_authorizer=env.authorize,
    )


def snapshot(env):
    return env.activation.snapshot(
        owner_context=env.owner,
    )


def prepare(env, release_id=None):
    return env.activation.prepare(
        env.first.release_id if release_id is None else release_id,
        owner_context=env.owner,
    )


def activate(env, plan=None):
    if plan is None:
        plan = prepare(env)

    return env.activation.activate(
        plan,
        plan.digest,
        owner_context=env.owner,
    )


async def second_release(env):
    original = env.release.receipt

    directory = original.directory.parent / (
        "jarvis-release-" + uuid4().hex
    )

    shutil.copytree(original.directory, directory)

    content = b"def value():\n    return 42\n\n# second release\n"

    (directory / PATH).write_bytes(content)

    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())

    transaction_id = uuid4().hex
    revision = "d" * 64

    manifest["transaction_id"] = transaction_id
    manifest["revision"] = revision

    for item in manifest["files"]:
        if item["path"] == PATH:
            item["sha256"] = hashlib.sha256(
                content
            ).hexdigest()

    raw = json.dumps(
        manifest,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    manifest_path.write_bytes(raw)

    receipt = replace(
        original,
        transaction_id=transaction_id,
        revision=revision,
        directory=directory,
        manifest_sha256=hashlib.sha256(raw).hexdigest(),
    )

    return await env.manager.register(
        receipt,
        receipt.manifest_sha256,
        owner_context=env.owner,
    )


async def test_initial_state(env):
    state = snapshot(env)

    assert state.active_release_id is None
    assert state.previous_release_id is None
    assert state.generation == 0


async def test_first_activation(env):
    result = activate(env)

    assert result.release_id == env.first.release_id
    assert snapshot(env).active_release_id == result.release_id
    assert snapshot(env).generation == 1


async def test_activation_survives_restart(env):
    activate(env)

    restored = reopen(env)

    assert restored.snapshot(
        owner_context=env.owner,
    ) == snapshot(env)


async def test_previous_release_preserved(env):
    activate(env)
    second = await second_release(env)

    result = activate(
        env,
        prepare(env, second.release_id),
    )

    state = snapshot(env)

    assert state.active_release_id == second.release_id
    assert state.previous_release_id == env.first.release_id
    assert state.generation == 2
    assert result.previous_release_id == env.first.release_id


async def test_unknown_release_blocked(env):
    with pytest.raises(ReleaseActivationError):
        prepare(env, "0" * 64)


async def test_wrong_approval_digest(env):
    plan = prepare(env)

    with pytest.raises(ReleaseActivationError):
        env.activation.activate(
            plan,
            "0" * 64,
            owner_context=env.owner,
        )

    assert snapshot(env).generation == 0


async def test_unauthorized_prepare(env):
    with pytest.raises(ReleaseActivationError):
        env.activation.prepare(
            env.first.release_id,
            owner_context=object(),
        )


async def test_unauthorized_activation(env):
    plan = prepare(env)

    with pytest.raises(ReleaseActivationError):
        env.activation.activate(
            plan,
            plan.digest,
            owner_context=object(),
        )

    assert snapshot(env).generation == 0


async def test_stale_plan_blocked(env):
    second = await second_release(env)

    first_plan = prepare(env)
    second_plan = prepare(env, second.release_id)

    activate(env, first_plan)

    with pytest.raises(ReleaseActivationError):
        activate(env, second_plan)

    assert snapshot(env).active_release_id == env.first.release_id


async def test_activation_replay_blocked(env):
    plan = prepare(env)
    activate(env, plan)

    with pytest.raises(ReleaseActivationError):
        activate(env, plan)

    assert snapshot(env).generation == 1


async def test_tampering_after_approval(env):
    plan = prepare(env)

    target = env.first.receipt.directory / PATH
    target.write_bytes(b"tampered = True\n")

    with pytest.raises(ReleaseValidationError):
        activate(env, plan)

    assert snapshot(env).generation == 0


async def test_changed_test_suite_blocked(env):
    service = reopen(env, suite_digest="0" * 64)

    with pytest.raises(ReleaseActivationError):
        service.prepare(
            env.first.release_id,
            owner_context=env.owner,
        )


async def test_atomic_activation(env):
    with closing(sqlite3.connect(env.activation_db)) as conn:
        with conn:
            conn.execute("""
                CREATE TRIGGER reject_activation
                BEFORE UPDATE ON activation_state
                BEGIN
                    SELECT RAISE(ABORT, 'Simulated failure');
                END
            """)

    plan = prepare(env)

    with pytest.raises(sqlite3.IntegrityError):
        activate(env, plan)

    assert snapshot(env).generation == 0

    with closing(sqlite3.connect(env.activation_db)) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM activation_history"
        ).fetchone()[0] == 0


async def test_concurrent_activation(env):
    plan = prepare(env)

    def attempt():
        try:
            reopen(env).activate(
                plan,
                plan.digest,
                owner_context=env.owner,
            )
            return "applied"

        except ReleaseActivationError:
            return "blocked"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))

    assert sorted(results) == ["applied", "blocked"]
    assert snapshot(env).generation == 1


async def test_existing_database_not_overwritten(env):
    activate(env)

    with pytest.raises(FileExistsError):
        ReleaseActivationService(
            env.activation_db,
            env.manager,
            env.validator,
            required_suite_digest=env.release.service.suite_digest,
            owner_authorizer=env.authorize,
            create=True,
        )

    assert snapshot(env).generation == 1


async def test_missing_database_not_created(env, tmp_path):
    missing = tmp_path / "missing.sqlite3"

    with pytest.raises(sqlite3.OperationalError):
        ReleaseActivationService(
            missing,
            env.manager,
            env.validator,
            required_suite_digest=env.release.service.suite_digest,
            owner_authorizer=env.authorize,
        )

    assert not missing.exists()
