import asyncio

import pytest

from development_manager.core.application import Application
from development_manager.core.contracts import ComponentState
from development_manager.core.exceptions import ComponentError

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
    LinuxWorkerResult,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueState,
)
from development_manager.execution.linux_worker_runtime import (
    LinuxWorkerRuntime,
)
from development_manager.execution.linux_worker_component import (
    LinuxWorkerComponent,
)
from development_manager.execution.linux_worker_service import (
    LinuxWorkerService,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)


@pytest.fixture
def env(tmp_path):
    store = LinuxWorkerQueueStore(
        tmp_path / "queue.sqlite3", create=True
    )

    runtime = LinuxWorkerRuntime(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
        poll_interval=0.05,
    )

    component = LinuxWorkerComponent(runtime)

    app = Application()
    app.registry.register(component)

    return app, component, store


def new_job():
    return LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        b"value = 42",
    )


def result_for(job, state):
    return LinuxWorkerResult(job.job_id, job.digest, state)


async def test_application_lifecycle(env):
    app, component, store = env

    await app.start()

    try:
        assert component.state == ComponentState.RUNNING
        assert component.snapshot().active

        health = await component.health_check()

        assert health.healthy
        assert not health.details["linux_worker"]["execution_ready"]
        assert health.details["linux_worker"]["health_state"] == "unknown"

    finally:
        await app.stop()

    assert component.state == ComponentState.STOPPED
    assert not component.snapshot().active


async def test_application_executes_job(env, monkeypatch):
    app, component, store = env

    async def execute(self, job):
        return result_for(job, LinuxWorkerJobState.PASSED)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    await app.start()

    try:
        job = new_job()
        component.submit(job)

        async with asyncio.timeout(5):
            while True:
                result = component.get_job(job.job_id)

                if result.state == LinuxWorkerQueueState.FINISHED:
                    break

                await asyncio.sleep(0.02)

        assert result.result.state == LinuxWorkerJobState.PASSED

    finally:
        await app.stop()

    assert store.summary().passed == 1


async def test_submission_requires_running_component(env):
    app, component, store = env

    with pytest.raises(ComponentError):
        component.submit(new_job())

    await app.start()
    await app.stop()

    with pytest.raises(ComponentError):
        component.submit(new_job())

    assert store.summary().total == 0


async def test_worker_failure_health(env, monkeypatch):
    app, component, store = env

    async def execute(self, job):
        return result_for(job, LinuxWorkerJobState.UNAVAILABLE)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    await app.start()

    try:
        component.submit(new_job())

        async with asyncio.timeout(5):
            while component.snapshot().active:
                await asyncio.sleep(0.02)

        health = await component.health_check()

        assert not health.healthy
        assert health.details["linux_worker"]["loop_state"] == "blocked"

        with pytest.raises(ComponentError):
            component.submit(new_job())

    finally:
        await app.stop()


async def test_application_graceful_shutdown(env, monkeypatch):
    app, component, store = env

    entered = asyncio.Event()
    release = asyncio.Event()

    async def execute(self, job):
        entered.set()
        await release.wait()

        return result_for(job, LinuxWorkerJobState.PASSED)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    await app.start()

    stopping = None

    try:
        component.submit(new_job())

        await asyncio.wait_for(entered.wait(), 5)

        stopping = asyncio.create_task(app.stop())
        await asyncio.sleep(0)

        assert not stopping.done()
        assert store.summary().running == 1

    finally:
        release.set()

        if stopping is not None:
            await asyncio.wait_for(stopping, 5)
        else:
            await app.stop()

    assert store.summary().finished == 1
    assert component.state == ComponentState.STOPPED
    assert not component.snapshot().active


import sys


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows and WSL required",
)
async def test_real_application_linux_worker(env):
    app, component, store = env

    async def execute(source):
        job = LinuxWorkerJob(
            LinuxWorkerOperation.SYNTAX_CHECK,
            source,
        )

        component.submit(job)

        async with asyncio.timeout(90):
            while True:
                result = component.get_job(job.job_id)

                if result.state == LinuxWorkerQueueState.FINISHED:
                    return result

                assert component.snapshot().active

                await asyncio.sleep(0.1)

    await app.start()

    try:
        assert component.state == ComponentState.RUNNING

        print("APPLICATION STARTED")

        first = await execute(b"value = 42")

        assert first.result.state == LinuxWorkerJobState.PASSED

        print("REAL APPLICATION TASK PASSED")

        second = await execute(b"def broken(:\n    pass\n")

        assert second.result.state == LinuxWorkerJobState.FAILED

        print("REAL APPLICATION SYNTAX ERROR DETECTED")

        health = await component.health_check()

        assert health.healthy
        assert health.details["linux_worker"]["execution_ready"]
        assert health.details["linux_worker"]["health_state"] == "ready"

        checks = await app.health_check()

        assert checks[component.metadata.name].healthy

        print("APPLICATION HEALTH OK")
        print("LINUX WORKER HEALTH OK")

    finally:
        await app.stop()

    assert component.state == ComponentState.STOPPED
    assert not component.snapshot().active
    assert store.summary().finished == 2

    print("APPLICATION SHUTDOWN OK")
    print("FULL WINDOWS LINUX INTEGRATION OK")
