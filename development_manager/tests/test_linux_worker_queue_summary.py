import sqlite3

import pytest

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerResult,
    LinuxWorkerJobState as State,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueError,
)
from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)


@pytest.fixture
def env(tmp_path):
    path = tmp_path / "queue.sqlite3"
    return LinuxWorkerQueueStore(path, create=True), path


def submit(store):
    job = LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        b"value = 42",
    )
    store.enqueue(job)
    return job


def test_empty_summary(env):
    store, path = env
    summary = store.summary()

    assert summary.total == 0
    assert summary.queued == 0
    assert summary.running == 0
    assert summary.active_job_id is None


def test_active_container(env):
    store, path = env

    job = submit(store)
    record = store.claim_next()
    name = PodmanSandboxCommand.new_name()

    store.reserve_container(
        job.job_id, record.attempt_id, name, fenced=True
    )

    summary = store.summary()

    assert summary.running == 1
    assert summary.active_job_id == job.job_id
    assert summary.active_attempt == 1
    assert summary.active_has_container
    assert summary.active_fenced

    store.confirm_container_removed(
        job.job_id, record.attempt_id, name
    )

    assert not store.summary().active_has_container


@pytest.mark.parametrize("state", list(State))
def test_result_counters(env, state):
    store, path = env

    for _ in range(2):
        job = submit(store)
        record = store.claim_next()

        store.finish(
            job.job_id,
            record.attempt_id,
            LinuxWorkerResult(job.job_id, job.digest, state),
        )

    submit(store)

    summary = store.summary()

    assert summary.total == 3
    assert summary.finished == 2
    assert summary.queued == 1
    assert summary.running == 0

    assert summary.passed == (
        2 if state == State.PASSED else 0
    )

    assert summary.failed == (
        2 if state == State.FAILED else 0
    )

    assert summary.other == (
        2 if state not in (State.PASSED, State.FAILED) else 0
    )


def test_summary_persistence(env):
    store, path = env

    job = submit(store)
    record = store.claim_next()

    reopened = LinuxWorkerQueueStore(path)

    assert reopened.summary() == store.summary()

    reopened.requeue_interrupted(
        job.job_id, record.attempt_id
    )

    summary = store.summary()

    assert summary.queued == 1
    assert summary.running == 0
    assert summary.active_job_id is None


@pytest.mark.parametrize("state,result", [
    ("invalid", None),
    ("queued", "passed"),
    ("finished", "invalid"),
])
def test_corrupt_summary_blocked(env, state, result):
    store, path = env
    job = submit(store)

    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE linux_worker_jobs SET state=?, result_state=? WHERE job_id=?",
            (state, result, job.job_id),
        )

    with pytest.raises(LinuxWorkerQueueError):
        store.summary()
