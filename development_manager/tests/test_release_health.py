import asyncio

from dataclasses import replace

import pytest

from development_manager.execution.release_health import (
    ReleaseHealthCheck,
    ReleaseHealthState as State,
)

from development_manager.execution.release_testing import (
    ReleaseTestingService,
)

from development_manager.execution.automatic_testing import (
    SandboxTestOutcome,
)

from development_manager.tests.test_release_activation import env

from development_manager.tests.test_release_manager import (
    reopen as reopen_registry,
)

from development_manager.tests.test_release_testing import (
    BASELINE, TEST_PATH, PATH,
)


async def check(env):
    service = ReleaseHealthCheck(
        env.manager, env.release.service
    )

    return await service.check(
        env.first.release_id,
        owner_context=env.owner,
    )


async def test_healthy_release(env):
    report = await check(env)

    assert report.healthy
    assert report.release_id == env.first.release_id
    assert report.testing.outcome.passed == 1


async def test_unhealthy_release(env):
    env.release.backend.outcome = SandboxTestOutcome(
        1, 0, 1, 0
    )

    assert (await check(env)).state == State.UNHEALTHY


async def test_skipped_test_not_healthy(env):
    env.release.backend.outcome = SandboxTestOutcome(
        0, 1, 0, 0, 1
    )

    assert not (await check(env)).healthy


async def test_health_timeout(env):
    env.release.backend.wait = True

    tester = ReleaseTestingService(
        env.validator,
        baseline_revision="a" * 40,
        baseline=BASELINE,
        test_paths=(TEST_PATH,),
        backend=env.release.backend,
        timeout_seconds=0.05,
    )

    report = await ReleaseHealthCheck(
        env.manager, tester
    ).check(env.first.release_id, owner_context=env.owner)

    assert report.state == State.TIMEOUT


async def test_backend_error(env):
    env.release.backend.error = RuntimeError("Unavailable")

    assert (await check(env)).state == State.ERROR


async def test_tampered_release_not_healthy(env):
    (env.first.receipt.directory / PATH).write_bytes(
        b"tampered = True\n"
    )

    assert (await check(env)).state == State.BLOCKED


async def test_unknown_release(env):
    service = ReleaseHealthCheck(
        env.manager, env.release.service
    )

    result = await service.check(
        "0" * 64, owner_context=env.owner
    )

    assert result.state == State.BLOCKED


async def test_unauthorized_health_check(env):
    service = ReleaseHealthCheck(
        env.manager, env.release.service
    )

    result = await service.check(
        env.first.release_id, owner_context=object()
    )

    assert result.state == State.BLOCKED


async def test_changed_suite_blocked(env):
    tester = ReleaseTestingService(
        env.validator,
        baseline_revision="a" * 40,
        baseline={
            **BASELINE,
            "jarvis/extra.py": b"enabled = True\n",
        },
        test_paths=(TEST_PATH,),
        backend=env.release.backend,
    )

    result = await ReleaseHealthCheck(
        env.manager, tester
    ).check(env.first.release_id, owner_context=env.owner)

    assert result.state == State.BLOCKED


async def test_mismatched_report_rejected(env):
    original_run = env.release.service.run

    async def wrong_report(receipt, expected_digest):
        result = await original_run(receipt, expected_digest)
        return replace(result, revision="0" * 64)

    env.release.service.run = wrong_report

    assert (await check(env)).state == State.ERROR


async def test_health_cancellation(env):
    env.release.backend.entered.clear()
    env.release.backend.wait = True

    task = asyncio.create_task(check(env))

    await asyncio.wait_for(
        env.release.backend.entered.wait(),
        timeout=5,
    )

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_health_after_registry_restart(env):
    registry = reopen_registry(env)

    result = await ReleaseHealthCheck(
        registry, env.release.service
    ).check(env.first.release_id, owner_context=env.owner)

    assert result.healthy
