import sqlite3

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
    LinuxWorkerResult,
)

from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueError,
    LinuxWorkerQueueState,
)

from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)


@pytest.fixture
def store(tmp_path):
    return LinuxWorkerQueueStore(
        tmp_path / "worker.sqlite3",
        create=True,
    )


def job(source=b"value = 42"):
    return LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        source,
    )


def claim(store):
    store.enqueue(job())
    return store.claim_next()


def result(record, state=LinuxWorkerJobState.PASSED):
    return LinuxWorkerResult(
        record.job.job_id,
        record.job.digest,
        state,
    )


def test_empty_queue(store):
    assert store.claim_next() is None
    assert store.current() is None


def test_fifo(store):
    first = job()
    second = job(b"value = 43")

    store.enqueue(first)
    store.enqueue(second)

    record = store.claim_next()

    assert record.job == first
    assert record.attempts == 1
    assert store.claim_next() is None

    store.finish(
        first.job_id, record.attempt_id, result(record)
    )

    assert store.claim_next().job == second


def test_duplicate_registration(store):
    request = job()

    assert store.enqueue(request) == store.enqueue(request)

    assert store.claim_next().job == request


def test_identity_conflict(store):
    request = job()
    store.enqueue(request)

    with pytest.raises(LinuxWorkerQueueError):
        store.enqueue(replace(request, payload=b"changed"))


def test_reopen_running(store, tmp_path):
    record = claim(store)
    name = PodmanSandboxCommand.new_name()

    store.reserve_container(
        record.job.job_id, record.attempt_id, name
    )

    restored = LinuxWorkerQueueStore(
        tmp_path / "worker.sqlite3"
    )

    current = restored.current()

    assert current.job == record.job
    assert current.attempt_id == record.attempt_id
    assert current.container_name == name
    assert restored.claim_next() is None


def test_wrong_attempt(store):
    record = claim(store)

    with pytest.raises(LinuxWorkerQueueError):
        store.finish(
            record.job.job_id,
            "0" * 32,
            result(record),
        )

    assert store.current() == record


def test_cleanup_required(store):
    record = claim(store)
    name = PodmanSandboxCommand.new_name()

    store.reserve_container(
        record.job.job_id, record.attempt_id, name
    )

    with pytest.raises(LinuxWorkerQueueError):
        store.finish(
            record.job.job_id,
            record.attempt_id,
            result(record),
        )

    with pytest.raises(LinuxWorkerQueueError):
        store.confirm_container_removed(
            record.job.job_id,
            record.attempt_id,
            PodmanSandboxCommand.new_name(),
        )

    store.confirm_container_removed(
        record.job.job_id, record.attempt_id, name
    )

    final = store.finish(
        record.job.job_id, record.attempt_id, result(record)
    )

    assert final.state == LinuxWorkerQueueState.FINISHED
    assert final.result.successful
    assert store.current() is None


def test_second_container_blocked(store):
    record = claim(store)

    store.reserve_container(
        record.job.job_id,
        record.attempt_id,
        PodmanSandboxCommand.new_name(),
    )

    with pytest.raises(LinuxWorkerQueueError):
        store.reserve_container(
            record.job.job_id,
            record.attempt_id,
            PodmanSandboxCommand.new_name(),
        )


def test_invalid_container_name(store):
    record = claim(store)

    with pytest.raises(ValueError):
        store.reserve_container(
            record.job.job_id,
            record.attempt_id,
            "unrelated-container",
        )


def test_wrong_result(store):
    record = claim(store)

    changed = replace(
        result(record), job_digest="0" * 64
    )

    with pytest.raises(LinuxWorkerQueueError):
        store.finish(
            record.job.job_id, record.attempt_id, changed
        )


def test_job_limit(store, monkeypatch):
    monkeypatch.setattr(LinuxWorkerQueueStore, "MAX_JOBS", 1)

    store.enqueue(job())

    with pytest.raises(LinuxWorkerQueueError):
        store.enqueue(job())


def test_storage_limit(store, monkeypatch):
    monkeypatch.setattr(LinuxWorkerQueueStore, "MAX_BYTES", 5)

    with pytest.raises(LinuxWorkerQueueError):
        store.enqueue(job())


def test_concurrent_claim(store):
    store.enqueue(job())
    store.enqueue(job())

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda _: store.claim_next(),
            range(2),
        ))

    assert sum(item is not None for item in results) == 1


def test_corrupted_payload(store, tmp_path):
    request = job()
    store.enqueue(request)

    with closing(sqlite3.connect(
        tmp_path / "worker.sqlite3"
    )) as conn:
        with conn:
            conn.execute("""
                UPDATE linux_worker_jobs
                SET payload = ? WHERE job_id = ?
            """, (b"tampered", request.job_id))

    with pytest.raises(LinuxWorkerQueueError):
        store.get(request.job_id)


def test_missing_database(tmp_path):
    path = tmp_path / "missing.sqlite3"

    with pytest.raises(sqlite3.OperationalError):
        LinuxWorkerQueueStore(path)

    assert not path.exists()


def test_finished_result_persists(store, tmp_path):
    record = claim(store)

    failure = LinuxWorkerResult(
        record.job.job_id,
        record.job.digest,
        LinuxWorkerJobState.FAILED,
        line=1,
        column=8,
    )

    completed = store.finish(
        record.job.job_id,
        record.attempt_id,
        failure,
    )

    restored = LinuxWorkerQueueStore(
        tmp_path / "worker.sqlite3"
    )

    assert restored.get(record.job.job_id) == completed
    assert restored.enqueue(record.job) == completed

    with pytest.raises(LinuxWorkerQueueError):
        restored.finish(
            record.job.job_id,
            record.attempt_id,
            failure,
        )


def pytest_job():
    return LinuxWorkerJob(
        LinuxWorkerOperation.PYTEST,
        b"{}",
        timeout_seconds=600,
    )


def pytest_report():
    return (
        b'{"status":"tested","exit_code":0,'
        b'"passed":5,"failed":0,"errors":0,"skipped":0}'
    )


def test_pytest_report_persists(store, tmp_path):
    request = pytest_job()
    store.enqueue(request)
    record = store.claim_next()

    outcome = replace(
        result(record),
        pytest_report=pytest_report(),
    )

    completed = store.finish(
        request.job_id,
        record.attempt_id,
        outcome,
    )

    restored = LinuxWorkerQueueStore(
        tmp_path / "worker.sqlite3"
    )

    assert restored.get(request.job_id) == completed
    assert completed.result.pytest_report == pytest_report()
    assert completed.result.successful


@pytest.mark.parametrize("raw", [
    None,
    b"",
    b"invalid JSON",
    b"{}",
    b"x" * 32769,
    pytest_report().replace(b'"passed":5', b'"passed":0'),
    pytest_report().replace(b'"failed":0', b'"failed":1'),
])
def test_invalid_pytest_report(store, raw):
    store.enqueue(pytest_job())
    record = store.claim_next()

    outcome = replace(
        result(record),
        pytest_report=raw,
    )

    with pytest.raises(LinuxWorkerQueueError):
        store.finish(
            record.job.job_id,
            record.attempt_id,
            outcome,
        )

    assert store.current() == record


def test_syntax_job_rejects_pytest_report(store):
    record = claim(store)

    outcome = replace(
        result(record),
        pytest_report=pytest_report(),
    )

    with pytest.raises(LinuxWorkerQueueError):
        store.finish(
            record.job.job_id,
            record.attempt_id,
            outcome,
        )


def test_pytest_interrupted_recovery(store):
    request = pytest_job()
    store.enqueue(request)
    record = store.claim_next()

    recovered = store.requeue_interrupted(
        request.job_id, record.attempt_id
    )

    assert recovered.state == LinuxWorkerQueueState.QUEUED
    assert recovered.result is None

    retry = store.claim_next()

    assert retry.job == request
    assert retry.attempts == 2
    assert retry.attempt_id != record.attempt_id


def test_pytest_recovery_exhausted(store):
    request = pytest_job()
    store.enqueue(request)

    for attempt in range(1, 4):
        record = store.claim_next()
        assert record.attempts == attempt

        recovered = store.requeue_interrupted(
            request.job_id, record.attempt_id
        )

    assert recovered.state == LinuxWorkerQueueState.FINISHED
    assert recovered.result.state == LinuxWorkerJobState.ERROR
    assert recovered.result.pytest_report is None
    assert store.claim_next() is None


def test_pytest_recovery_requires_cleanup(store):
    store.enqueue(pytest_job())
    record = store.claim_next()
    name = PodmanSandboxCommand.new_name()

    store.reserve_container(
        record.job.job_id,
        record.attempt_id,
        name,
        fenced=True,
    )

    with pytest.raises(LinuxWorkerQueueError):
        store.requeue_interrupted(
            record.job.job_id,
            record.attempt_id,
        )

    store.confirm_container_removed(
        record.job.job_id,
        record.attempt_id,
        name,
    )

    recovered = store.requeue_interrupted(
        record.job.job_id,
        record.attempt_id,
    )

    assert recovered.state == LinuxWorkerQueueState.QUEUED
